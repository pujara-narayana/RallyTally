import numpy as np
import torch

from ballfinder.finding import Score, find, follow, visibility
from ballfinder.finding import score as score_all
from ballfinder.model import BallNet
from ballfinder.sessions import height_group


class YellowSpotter(torch.nn.Module):
    """Stands in for a trained model: marks the brightest yellow spot that moves, at half detail like the real one."""

    stride = 2

    def __init__(self):
        super().__init__()
        self.unused = torch.nn.Parameter(torch.zeros(1))

    def forward(self, frames):
        yellow = torch.nn.functional.avg_pool2d(frames[:, 1::3] - frames[:, 2::3], 2)
        moving = yellow - yellow.min(1, keepdim=True).values
        return (moving - 0.06) * 200


def test_finding_and_scoring_agree_with_the_right_answers(match):
    score, clip = Score(), match.clips()[0]  # the ball stays clear of the net in this one
    guesses = find(YellowSpotter(), clip, match.clips()[0].views())
    score.add(clip, guesses, match.clips()[0].views())
    result = score.summary()
    assert result["frames"] == len(guesses) == 12
    assert result["f1"] == 1, result


def test_following_the_flight_agrees_with_the_right_answers(match):
    clip = match.clips()[0]
    labels, found = clip.labels(), follow(YellowSpotter(), clip, clip.views())
    seen = [i for i, guess in enumerate(found) if guess]
    assert len(seen) >= 10
    assert all(abs(found[i]["x"] - labels[i]["x"]) < 6 and abs(found[i]["y"] - labels[i]["y"]) < 6 for i in seen)


def test_scoring_counts_each_kind_of_mistake(match):
    clip, both = match.clips()[0], match.clips()[0].views()
    on_far = both[0].to_frame(np.array([700, 200]))
    ball = {"state": "ball", "x": on_far[0], "y": on_far[1], "by": "person"}
    clip.save_labels(
        {0: ball, 1: ball, 2: ball, 3: {"state": "none", "by": "person"}, 4: {"state": "unseen", "by": "person"}}
    )
    right = {"x": on_far[0] + 1, "y": on_far[1], "score": 0.9}
    wrong = {"x": on_far[0] + 100, "y": on_far[1], "score": 0.9}
    score = Score()
    score.add(clip, [right, wrong, None, right, right] + [None] * 7, both)
    assert score.summary() == {
        "f1": round(2 / 6, 4),  # 1 found, out of 3 balls and 3 finds claimed
        "far": {"balls": 3, "found": 0.3333, "typical_error_px": 1.0},
        "near": {"balls": 0, "found": None, "typical_error_px": None},
        "frames": 4,
        "false_alarms": 0.5,
    }


def test_the_pilot_counts_unseen_balls_where_they_would_be(match):
    clip, both = match.clips()[0], match.clips()[0].views()
    a, b = both[0].to_frame(np.array([700, 200])), both[0].to_frame(np.array([720, 200]))
    clip.save_labels(
        {
            0: {"state": "ball", "x": a[0], "y": a[1], "by": "person"},
            1: {"state": "unseen", "by": "person"},
            2: {"state": "ball", "x": b[0], "y": b[1], "by": "person"},
            3: {"state": "none", "by": "person"},
        }
    )
    match.clips()[1].save_labels({})
    assert visibility(match) == {"far": [2, 1], "near": [0, 0]}


def test_the_model_starts_out_seeing_nothing_and_keeps_the_input_size():
    model = BallNet().eval()
    with torch.no_grad():
        maps = model(torch.rand(1, 9, 288, 512)).sigmoid()
    assert maps.shape == (1, 3, 144, 256) and maps.max() < 0.1
    assert 1.4e6 < sum(p.numel() for p in model.parameters()) < 1.6e6, "about the size of WASB"


def test_scores_are_split_by_height_place_and_light(match):
    match.info |= {"place": "outdoor", "light": "sunny"}
    match.save()
    groups = score_all(YellowSpotter(), [match])
    assert set(groups) == {"all", height_group(match), "outdoor", "sunny"}
    assert groups["all"].frames == groups["outdoor"].frames == 24
