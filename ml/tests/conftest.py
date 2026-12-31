import json

import pytest

from ballfinder import demo, sessions


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setattr(sessions, "ROOT", tmp_path)
    monkeypatch.setattr(demo, "ROOT", tmp_path)
    return tmp_path


@pytest.fixture
def match(data):
    """A small pretend match, labeled perfectly and treated as real footage."""
    session = demo.make("match", clips=2, frames=12, size=(1920, 1080))
    session.info |= {"rights": "own", "clicks": json.loads((session.folder / "true-clicks.json").read_text())}
    session.save()
    for clip in session.clips():
        answers = json.loads((clip.folder / "answers.json").read_text())
        labels = {
            i: {"state": "ball", "x": a[0], "y": a[1], "by": "person"} if a else {"state": "none", "by": "person"}
            for i, a in enumerate(answers)
        }
        clip.save_labels(labels)
    return session
