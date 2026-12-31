"""Runs the model on a clip, and scores it against what a person marked."""

from collections.abc import Iterator
from dataclasses import dataclass, field

import cv2
import numpy as np
import torch

from .court import View
from .model import FRAMES, BallNet
from .paths import link
from .samples import stack, to_model
from .sessions import Clip, Session, height_group

THRESHOLD = 0.5
# A find counts when it is this close, in view pixels: about one and a half ball widths at the far baseline.
CLOSE_ENOUGH = 8.0


def device() -> torch.device:
    if torch.cuda.is_available():
        return torch.device("cuda")
    return torch.device("mps" if torch.backends.mps.is_available() else "cpu")


def peaks(maps: np.ndarray, stride: int) -> list[tuple[float, float, float] | None]:
    """The strongest spot in each heatmap: x, y in view pixels, and how sure the model is."""
    found = []
    for heat in maps:
        row, column = np.unravel_index(int(heat.argmax()), heat.shape)
        score = float(heat[row, column])
        if score < THRESHOLD:
            found.append(None)
            continue
        top, left = max(0, row - 3), max(0, column - 3)
        near = heat[top : row + 4, left : column + 4]
        weight = np.where(near > 0.3 * score, near, 0)
        ys, xs = np.mgrid[top : top + near.shape[0], left : left + near.shape[1]] + 0.5
        total = weight.sum()
        found.append((float((xs * weight).sum() / total * stride), float((ys * weight).sum() / total * stride), score))
    return found


@torch.inference_mode()
def _look(model: BallNet, clip: Clip, both: tuple[View, View]) -> Iterator[tuple[View, int, np.ndarray]]:
    """Looks at every frame once in each view, three at a time, as the phone will. Gives view, frame and heatmap."""
    where = next(model.parameters()).device
    count = len(clip)
    starts = list(range(0, count - FRAMES + 1, FRAMES))
    if starts and starts[-1] + FRAMES < count:
        starts.append(count - FRAMES)
    for view in both:
        for start in starts:
            frames = [clip.view_frame(view, start + i) for i in range(FRAMES)]
            maps = model(to_model(stack(frames)[None], where)).sigmoid()[0].float().cpu().numpy()
            for i, heat in enumerate(maps):
                yield view, start + i, heat


def find(model: BallNet, clip: Clip, both: tuple[View, View]) -> list[dict | None]:
    """The single best spot in each frame, judged on its own. Positions are in frame pixels."""
    results: list[dict | None] = [None] * len(clip)
    for view, index, heat in _look(model, clip, both):
        peak, known = peaks(heat[None], model.stride)[0], results[index]
        if peak and (known is None or peak[2] > known["score"]):
            x, y = view.to_frame(np.array(peak[:2]))
            results[index] = {"x": float(x), "y": float(y), "score": peak[2]}
    return results


def follow(model: BallNet, clip: Clip, both: tuple[View, View], most: int = 25) -> list[dict | None]:
    """Like `find`, but looks at every likely spot and keeps only those on a believable flight path."""
    spots: list[list[tuple[float, float, float]]] = [[] for _ in range(len(clip))]
    for view, index, heat in _look(model, clip, both):
        rows, columns = np.where((heat == cv2.dilate(heat, np.ones((9, 9)))) & (heat > THRESHOLD))
        best = np.argsort(-heat[rows, columns])[:most]
        for row, column in zip(rows[best], columns[best], strict=True):
            top, left = max(0, row - 3), max(0, column - 3)
            near = heat[top : row + 4, left : column + 4]
            peak = peaks(near[None], model.stride)[0]
            x, y = view.to_frame(np.array([peak[0] + left * model.stride, peak[1] + top * model.stride]))
            spots[index].append((float(x), float(y), peak[2]))
    path = link(spots, clip.session.size[0], clip.session.info["video"]["fps"])
    return [dict(zip(("x", "y", "score"), path[i], strict=True)) if i in path else None for i in range(len(clip))]


@dataclass
class Area:
    balls: int = 0
    found: int = 0
    errors: list[float] = field(default_factory=list)  # frame pixels


@dataclass
class Score:
    far: Area = field(default_factory=Area)
    near: Area = field(default_factory=Area)
    frames: int = 0
    false_alarms: int = 0  # frames where the model pointed at something that is not the ball

    def add(self, clip: Clip, guesses: list[dict | None], both: tuple[View, View]) -> None:
        far = both[0]
        for index, label in clip.checked().items():
            if label["state"] == "unseen":
                continue
            self.frames += 1
            guess = guesses[index]
            if label["state"] == "none":
                self.false_alarms += guess is not None
                continue
            truth = np.array([label["x"], label["y"]])
            view, area = (far, self.far) if far.contains(truth) else (both[1], self.near)
            area.balls += 1
            if guess is None:
                continue
            gap = float(np.hypot(guess["x"] - truth[0], guess["y"] - truth[1]))
            if gap <= CLOSE_ENOUGH * view.scale:
                area.found += 1
                area.errors.append(gap)
            else:
                self.false_alarms += 1

    def merge(self, other: "Score") -> None:
        for mine, theirs in ((self.far, other.far), (self.near, other.near)):
            mine.balls += theirs.balls
            mine.found += theirs.found
            mine.errors += theirs.errors
        self.frames += other.frames
        self.false_alarms += other.false_alarms

    @property
    def f1(self) -> float:
        found, balls = self.far.found + self.near.found, self.far.balls + self.near.balls
        total = balls + found + self.false_alarms
        return 2 * found / total if total else 0.0

    def summary(self) -> dict:
        def area(a: Area) -> dict:
            return {
                "balls": a.balls,
                "found": round(a.found / a.balls, 4) if a.balls else None,
                "typical_error_px": round(float(np.median(a.errors)), 2) if a.errors else None,
            }

        return {
            "f1": round(self.f1, 4),
            "far": area(self.far),
            "near": area(self.near),
            "frames": self.frames,
            "false_alarms": round(self.false_alarms / self.frames, 4) if self.frames else None,
        }


def score(model: BallNet, sessions: list[Session]) -> dict[str, Score]:
    """One score for everything, then one for each camera height, place and light, so a weak spot cannot hide."""
    model.eval()
    groups: dict[str, Score] = {"all": Score()}
    for session in sessions:
        one = Score()
        for clip in session.clips():
            both = clip.views()
            if both and clip.checked():
                one.add(clip, find(model, clip, both), both)
        if one.frames:
            for name in ("all", height_group(session), session.place, session.info.get("light")):
                if name:
                    groups.setdefault(name, Score()).merge(one)
    return groups


def visibility(session: Session) -> dict:
    """The pilot question: when the ball is in play on the far side, how often can a person see it?"""
    if session.camera() is None:
        raise SystemExit("Mark the court first: uv run ballfinder label")
    counts = {"far": [0, 0], "near": [0, 0]}  # seen, not seen
    for clip in session.clips():
        labels, both = clip.checked(), clip.views()
        spots = {i: np.array([v["x"], v["y"]]) for i, v in labels.items() if v["state"] == "ball"}
        for index, label in labels.items():
            if label["state"] == "none" or not spots:
                continue
            # An unseen ball is counted where it would be, judging by the frames around it.
            place = [np.interp(index, sorted(spots), [spots[i][axis] for i in sorted(spots)]) for axis in (0, 1)]
            side = counts["far" if both[0].contains(np.array(place)) else "near"]
            side[label["state"] == "unseen"] += 1
    return counts
