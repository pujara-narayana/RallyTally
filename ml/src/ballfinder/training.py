"""Teaches the model. Each run gets its own folder in ml/runs with the model, its settings and its scores."""

import json
import time
from pathlib import Path

import numpy as np
import torch
from torch.nn import functional as F
from torch.utils.data import DataLoader, Sampler

from .finding import device, peaks, score
from .model import BallNet
from .samples import Samples, backdrops, batches, moments, to_model
from .sessions import Session, all_sessions

RUNS = Path(__file__).parents[2] / "runs"


def ball_loss(scores: torch.Tensor, target: torch.Tensor, counts: torch.Tensor) -> torch.Tensor:
    """Quality focal loss, as in WASB: most attention goes where the guess is furthest from the target.

    Returns one value per sample. `counts` switches off frames where nobody knows the answer.
    """
    # Full precision here: tiny values matter, and half precision would lose them.
    scores, target = scores.float(), target.float()
    per_pixel = (scores.sigmoid() - target).abs() ** 2 * F.binary_cross_entropy_with_logits(
        scores, target, reduction="none"
    )
    return (per_pixel.sum((2, 3)) * counts).sum(1) / counts.sum(1).clamp(min=1)


# What may be done with a model, from free to strict. A model follows the strictest footage it ever learned from.
TERMS = ("open", "noncommercial", "private")


def _terms(session: Session) -> str:
    rights = session.info["rights"]
    return rights if rights in TERMS else "open"


def strictest(terms: list[str]) -> str:
    return max(terms, key=TERMS.index)


class HardFirst(Sampler[int]):
    """Shows samples the model got wrong more often. Every sample keeps some chance."""

    def __init__(self, size: int, per_round: int, seed: int):
        self.losses = np.full(size, np.nan)
        self.per_round = per_round
        self.rng = np.random.default_rng(seed)

    def note(self, indexes: np.ndarray, losses: np.ndarray) -> None:
        self.losses[indexes] = losses

    def __len__(self) -> int:
        return self.per_round

    def __iter__(self):
        known = self.losses[~np.isnan(self.losses)]
        usual = np.median(known) if len(known) else 1.0
        weight = np.where(np.isnan(self.losses), 1.0, np.clip(self.losses / max(usual, 1e-9), 0.3, 4.0))
        yield from self.rng.choice(len(weight), self.per_round, p=weight / weight.sum()).tolist()


def load(path: Path, where: torch.device | None = None) -> tuple[BallNet, dict]:
    saved = torch.load(path, map_location="cpu", weights_only=True)
    model = BallNet(**saved["about"]["model"])
    model.load_state_dict(saved["weights"])
    return model.to(where or device()).eval(), saved["about"]


def train(
    name: str,
    start_from: Path | None = None,
    practice: bool = False,
    rounds: int = 20,
    steps: int = 300,
    batch: int = 8,
    rate: float = 1e-3,
    made_up: float = 0.3,
    stem_stride: int = 2,
    use_private: bool = False,
    workers: int = 6,
    check_size: int = 160,
    seed: int = 0,
) -> Path:
    folder = RUNS / name
    if folder.exists():
        raise SystemExit(f"runs/{name} already exists. Pick another name.")
    allowed = {"own", "licensed", "noncommercial"} | ({"private"} if use_private else set())
    usable = [s for s in all_sessions() if s.info["rights"] in allowed]
    learn = [s for s in usable if s.info["split"] == "train"]
    check = [s for s in usable if s.info["split"] == "val"]
    real = [] if practice else moments(learn)
    if not practice and not real:
        raise SystemExit(
            "No labeled training footage yet. Label some, or use --practice to train on made-up balls only."
        )

    torch.manual_seed(seed)
    where = device()
    if start_from:
        model, before = load(start_from, where)
    else:
        model, before = BallNet(stem_stride=stem_stride).to(where), {}
    per_round = steps * batch
    share = 1.0 if practice else made_up
    # Real moments may repeat within a round; made-up balls are always new.
    extra = round(len(real) * share / (1 - share)) if real and share < 1 else per_round
    data = Samples(real, backdrops(learn), extra, model.stride)
    sampler = HardFirst(len(data), per_round, seed)
    about = {
        "model": model.settings,
        "started_from": str(start_from) if start_from else None,
        "sessions": sorted({s.name for s in learn} if real or data.empty else set()),
        "terms": strictest([before.get("terms", "open"), *(_terms(s) for s in learn)]),
        "real_moments": len(real),
        "settings": {"rounds": rounds, "steps": steps, "batch": batch, "rate": rate, "made_up": share, "seed": seed},
    }
    folder.mkdir(parents=True)
    optimizer = torch.optim.AdamW(model.parameters(), lr=rate, weight_decay=1e-4)
    schedule = torch.optim.lr_scheduler.OneCycleLR(optimizer, rate, total_steps=rounds * steps, pct_start=0.1)
    made_up_check = batches(Samples([], data.empty, check_size, model.stride, augment=False), batch, min(workers, 2))
    best, history = -1.0, []
    print(f"{len(real)} real moments, {share:.0%} made-up balls, on {where.type}")
    for number in range(1, rounds + 1):
        began = time.monotonic()
        data.round = number
        loader = batches(data, batch, workers, sampler)
        model.train()
        total = 0.0
        for frames, target, counts, indexes in loader:
            # Half precision is faster on rented NVIDIA cards, but hangs on Macs with this PyTorch version.
            with torch.autocast(where.type, torch.bfloat16, enabled=where.type == "cuda"):
                scores = model(to_model(frames, where))
            losses = ball_loss(scores, torch.from_numpy(target).to(where), torch.from_numpy(counts).to(where))
            optimizer.zero_grad()
            losses.mean().backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 5.0)
            optimizer.step()
            schedule.step()
            losses = losses.detach().cpu().numpy()
            sampler.note(indexes, losses)
            total += float(losses.mean())
        line = {"round": number, "loss": round(total / steps, 3), "made_up_found": made_up_score(model, made_up_check)}
        if check:
            line |= score(model, check)["all"].summary()
        worth = line.get("f1", line["made_up_found"])
        line["seconds"] = round(time.monotonic() - began)
        history.append(line)
        print(json.dumps(line), flush=True)
        weights = {k: v.detach().cpu() for k, v in model.state_dict().items()}
        about["scores"] = line
        torch.save({"weights": weights, "about": about}, folder / "last.pt")
        if worth >= best:  # equally good on the check, but it has seen more
            best = worth
            torch.save({"weights": weights, "about": about}, folder / "best.pt")
        (folder / "history.json").write_text(json.dumps(history, indent=1))
    return folder / "best.pt"


@torch.inference_mode()
def made_up_score(model: BallNet, loader: DataLoader) -> float:
    """Share of frames answered correctly: the ball found in the right place, or rightly nothing."""
    model.eval()
    where = next(model.parameters()).device
    right = total = 0
    for frames, target, _, _ in loader:
        maps = model(to_model(frames, where)).sigmoid().float().cpu().numpy()
        for heat, truth in zip(maps.reshape(-1, *maps.shape[2:]), target.reshape(-1, *maps.shape[2:]), strict=True):
            guess, answer = peaks(heat[None], model.stride)[0], peaks(truth[None], model.stride)[0]
            total += 1
            if guess and answer:
                right += np.hypot(guess[0] - answer[0], guess[1] - answer[1]) <= 8
            else:
                right += guess is None and answer is None
    return round(float(right) / total, 4)  # a plain number, or the saved model cannot be loaded safely
