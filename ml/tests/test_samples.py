import numpy as np

from ballfinder import samples
from ballfinder.finding import peaks


def test_real_moments_put_the_target_on_the_ball(match):
    real = samples.moments([match])
    assert {m.view.name for m in real} == {"far", "whole"}
    data = samples.Samples(real, [], 0, stride=2)
    seen = 0
    for i in range(len(data)):
        frames, target, counts, _ = data[i]
        assert frames.shape == (9, 288, 512) and target.shape == (3, 144, 256) and counts.sum() == 3
        for k, peak in enumerate(peaks(target, 2)):
            if peak is None or not (8 < peak[0] < 504 and 8 < peak[1] < 280):
                continue
            x, y = int(peak[0]), int(peak[1])
            image = frames[3 * k : 3 * k + 3] / 255
            # Yellow stands out from the court: more green than blue, more so than in the surroundings.
            yellow = image[1] - image[2]
            assert yellow[y - 3 : y + 4, x - 3 : x + 4].max() > np.median(yellow) + 0.02
            seen += 1
    assert seen > 10


def test_unseen_balls_neither_teach_nor_punish(match):
    clip = match.clips()[0]
    labels = clip.labels()
    labels[4] = {"state": "unseen", "by": "person"}
    clip.save_labels(labels)
    moment = next(m for m in samples.moments([match]) if m.clip.name == clip.name and m.start == 4)
    counts = samples.Samples([moment], [], 0, 2)[0][2]
    assert counts.tolist() == [0, 1, 1]


def test_guesses_by_the_model_are_never_training_data(match):
    for clip in match.clips():
        clip.save_labels({k: v | {"by": "model"} for k, v in clip.labels().items()})
    assert samples.moments([match]) == []


def test_the_ball_is_averaged_away_for_backdrops(match):
    clip, (far, _) = match.clips()[0], match.clips()[0].views()
    empty = clip.view_frame(far, None).astype(int)
    for i, label in clip.labels().items():
        if label["state"] == "ball" and far.contains((label["x"], label["y"])):
            x, y = far.to_view((label["x"], label["y"])).astype(int)
            box = np.s_[max(0, y - 3) : y + 4, max(0, x - 3) : x + 4]
            shown = clip.view_frame(far, i).astype(int)
            assert np.abs(shown[box] - empty[box]).max() > 15


def test_made_up_balls_are_new_each_round_but_fixed_when_checking():
    data = samples.Samples([], [], 4, 2)
    first = data[0][0]
    data.round = 1
    assert not np.array_equal(first, data[0][0])
    fixed = samples.Samples([], [], 4, 2, augment=False)
    assert np.array_equal(fixed[1][0], fixed[1][0])
