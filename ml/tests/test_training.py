import json
import subprocess
import sys

import pytest
import torch

from ballfinder import exporting, training


@pytest.fixture
def quick(tmp_path, monkeypatch):
    monkeypatch.setattr(training, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(training, "device", lambda: torch.device("cpu"))
    return {"rounds": 1, "steps": 2, "batch": 2, "workers": 0, "check_size": 4}


def test_the_model_can_learn_one_example():
    """The simplest proof that model, loss and targets fit together."""
    from ballfinder.finding import peaks
    from ballfinder.model import BallNet
    from ballfinder.samples import Samples

    torch.manual_seed(0)
    data = Samples([], [], 60, 2, augment=False)
    frames, target = next((f, t) for f, t, *_ in (data[i] for i in range(60)) if (t.max((1, 2)) > 0.9).all())
    frames, target = torch.from_numpy(frames) / 255, torch.from_numpy(target)
    frames, target = frames[None, :, 64:224, 128:384], target[None, :, 32:112, 64:192]
    if (target.amax((2, 3)) < 0.9).any():
        target = torch.zeros_like(target)
        target[0, :, 40, 60] = 1
    model = BallNet()
    optimizer = torch.optim.AdamW(model.parameters(), 3e-3)
    first = None
    for _ in range(60):
        loss = training.ball_loss(model(frames), target, torch.ones(1, 3)).mean()
        first = first or float(loss)
        optimizer.zero_grad()
        loss.backward()
        optimizer.step()
    assert float(loss) < first / 5
    guesses, answers = peaks(model(frames).sigmoid()[0].detach().numpy(), 2), peaks(target[0].numpy(), 2)
    assert all(g and abs(g[0] - a[0]) < 4 and abs(g[1] - a[1]) < 4 for g, a in zip(guesses, answers, strict=True))


def test_test_sessions_and_practice_are_never_trained_on(match, quick):
    match.info["split"] = "test"
    match.save()
    with pytest.raises(SystemExit, match="No labeled training footage"):
        training.train("a", **quick)
    match.info |= {"split": "train", "rights": "practice"}
    match.save()
    with pytest.raises(SystemExit, match="No labeled training footage"):
        training.train("b", **quick)


def test_private_footage_marks_the_model_for_good(match, quick):
    match.info["rights"] = "private"
    match.save()
    with pytest.raises(SystemExit):
        training.train("without-asking", **quick)
    tainted = training.train("experiment", use_private=True, **quick)
    assert training.load(tainted)[1]["terms"] == "private"

    match.info["rights"] = "own"
    match.save()
    later = training.train("later", start_from=tainted, **quick)
    assert training.load(later)[1]["terms"] == "private", "training on from it does not wash it clean"
    with pytest.raises(SystemExit, match="owner did not agree"):
        exporting.export(later)

    clean = training.train("clean", **quick)
    _, about = training.load(clean)
    assert about["terms"] == "open" and about["sessions"] == ["match"]
    assert json.loads((clean.parent / "history.json").read_text())[0]["round"] == 1


def test_noncommercial_footage_is_allowed_but_the_limit_travels_with_the_model(match, quick, monkeypatch):
    monkeypatch.setattr(exporting, "FAR_SIZE", (256, 64))
    monkeypatch.setattr(exporting, "WHOLE_SIZE", (128, 96))
    match.info["rights"] = "noncommercial"
    match.save()
    results = exporting.export(training.train("nc", **quick))
    assert all("Non-commercial" in r["license"] for r in results)


def test_an_exported_model_gives_the_same_answers(match, quick, monkeypatch):
    # Small pictures convert faster and prove the same thing.
    monkeypatch.setattr(exporting, "FAR_SIZE", (256, 64))
    monkeypatch.setattr(exporting, "WHOLE_SIZE", (128, 96))
    results = exporting.export(training.train("ship", practice=True, **quick))
    assert [r["largest_difference"] < 0.02 for r in results] == [True, True]


def test_a_run_with_helpers_ends_by_itself(tmp_path):
    """On a Mac, PyTorch's own way of sharing data between processes left the finished program hanging."""
    code = (
        "from ballfinder.samples import Samples, batches\n"
        "if __name__ == '__main__':\n"
        "    print(sum(len(b[0]) for b in batches(Samples([], [], 4, 2, augment=False), 2, 2)))\n"
    )
    script = tmp_path / "run.py"
    script.write_text(code)
    done = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, timeout=30)
    assert done.stdout.strip() == "4"


def test_a_saved_model_loads_again_after_finding_balls(quick, monkeypatch):
    monkeypatch.setattr(training, "peaks", lambda maps, stride: [(1.0, 1.0, 0.9)] * len(maps))  # it finds every ball
    _, about = training.load(training.train("found", practice=True, **quick))
    assert about["scores"]["made_up_found"] == 1
