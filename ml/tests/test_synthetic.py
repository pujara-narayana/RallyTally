import numpy as np

from ballfinder.court import Camera
from ballfinder.synthetic import add_ball, draw_court, flight


def test_balls_fly_like_balls():
    for seed in range(40):
        path = flight(np.random.default_rng(seed), 0.5)
        speed = np.linalg.norm(np.diff(path, axis=0), axis=1) * 960
        assert len(path) == 480
        assert path[:, 2].min() > 0.03, "never under the floor"
        assert speed.max() < 60 and np.abs(np.diff(path, axis=0)).max() < 0.07, "no jumps"


def test_the_reported_spot_is_where_the_ball_was_drawn():
    camera = Camera.behind_baseline(1920, 1080)
    empty = np.full((1080, 1920, 3), 60, np.uint8)
    checked = 0
    for seed in range(30):
        frames, spots = add_ball([empty] * 3, camera, 60, np.random.default_rng(seed))
        for frame, spot in zip(frames, spots, strict=True):
            change = np.abs(frame.astype(float) - 60).sum(2)
            if spot is None or not (40 < spot[0] < 1880 and 40 < spot[1] < 1040) or change.sum() == 0:
                continue
            ys, xs = np.mgrid[0:1080, 0:1920] + 0.5
            middle = np.array([(xs * change).sum(), (ys * change).sum()]) / change.sum()
            assert np.hypot(*(middle - spot)) < 5
            checked += 1
    assert checked > 20
    assert (empty == 60).all(), "the original is not changed"


def test_every_kind_of_court_can_be_drawn():
    rng = np.random.default_rng(0)
    for i in range(24):
        camera = Camera.anywhere(rng, 640, 360)
        court = draw_court(camera, 640, 360, rng, ("indoor", "outdoor")[i % 2])
        assert court.shape == (360, 640, 3) and court.dtype == np.uint8 and court.std() > 5
