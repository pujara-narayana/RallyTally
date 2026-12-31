import numpy as np
import pytest

from ballfinder.court import BALL_DIAMETER, CLICK_POINTS, LENGTH, NET_Y, Camera, views


@pytest.mark.parametrize(("up", "back"), [(1.6, 4.0), (3.0, 6.4), (5.0, 9.0)])
def test_four_rough_clicks_recover_the_camera(up, back):
    camera = Camera.behind_baseline(3840, 2160, up, back)
    clicks = camera.project(CLICK_POINTS)[0] + np.array([[1, -1], [-1, 1], [1, 1], [-1, -1]])
    found, error = Camera.from_clicks(clicks, 3840, 2160)
    assert error < 10  # the labeling page allows 38
    assert found.position[2] == pytest.approx(up, abs=0.15)
    assert -found.position[1] == pytest.approx(back, abs=0.6)


def test_clicks_in_the_wrong_order_are_noticed():
    clicks = Camera.behind_baseline(3840, 2160).project(CLICK_POINTS)[0][[3, 0, 2, 1]]
    try:
        _, error = Camera.from_clicks(clicks, 3840, 2160)
    except ValueError:
        return
    assert error > 38  # the labeling page refuses anything above 1% of the width


def test_any_camera_a_person_might_set_up_is_understood():
    """Low, high, off-center, panned and tilted: rough clicks still give the height and a useful far view."""
    rng = np.random.default_rng(1)
    heights = []
    for _ in range(60):
        camera = Camera.anywhere(rng, 3840, 2160)
        clicks = camera.project(CLICK_POINTS)[0] + rng.uniform(-1, 1, (4, 2))
        found, error = Camera.from_clicks(clicks, 3840, 2160)
        assert error < 10
        assert found.position[2] == pytest.approx(camera.position[2], rel=0.12)
        far, _ = views(found, 3840, 2160)
        spots = camera.project(np.array([[x, LENGTH, z] for x in (-5.4, 5.4) for z in (0, 2.5)]))[0]
        assert all(far.contains(spot) for spot in spots)
        heights.append(camera.position[2])
    assert min(heights) < 1.4 and max(heights) > 5


def test_a_higher_camera_judges_depth_better():
    low, high = (Camera.behind_baseline(3840, 2160, up=up).far_depth_per_pixel() for up in (1.5, 4))
    assert low == pytest.approx(0.22, abs=0.03) and high < low / 2


def test_a_low_camera_sees_the_far_court_only_through_the_net():
    assert Camera.behind_baseline(3840, 2160, up=1.5).far_court_above_net() == 0
    assert Camera.behind_baseline(3840, 2160, up=2.2).far_court_above_net() == 0
    assert 0.25 < Camera.behind_baseline(3840, 2160, up=3).far_court_above_net() < 0.4


@pytest.mark.parametrize("size", [(3840, 2160), (1920, 1080)])
def test_the_far_view_covers_the_far_court_and_keeps_the_ball_big_enough(size):
    camera = Camera.behind_baseline(*size)
    far, whole = views(camera, *size)
    for x in (-5.4, 0, 5.4):
        for y, z in ((LENGTH, 0), (LENGTH, 3), (NET_Y + 2, 0.5)):
            if y == LENGTH or abs(x) < 5:
                assert far.contains(camera.project(np.array([x, y, z]))[0][0])
    ball = camera.focal * BALL_DIAMETER / (LENGTH + 6.4) / far.scale
    assert ball > 5
    assert whole.contains((0, 0)) and whole.contains((size[0] - 1, size[1] - 1))


def test_a_view_cuts_exactly_where_it_says():
    camera = Camera.behind_baseline(1920, 1080)
    for view in views(camera, 1920, 1080):
        frame = np.zeros((1080, 1920, 3), np.uint8)
        frame[376:384, 956:964] = 255  # centred on (960, 380), counting pixel edges
        cut = view.cut(frame).astype(float).mean(2)
        ys, xs = np.mgrid[0 : cut.shape[0], 0 : cut.shape[1]] + 0.5
        middle = (xs * cut).sum() / cut.sum(), (ys * cut).sum() / cut.sum()
        assert middle == pytest.approx(view.to_view((960, 380)), abs=0.1)
        assert view.to_frame(view.to_view((123, 456))) == pytest.approx((123, 456))


def test_a_turned_and_zoomed_camera_is_found_again():
    """From points in the stands only, with some noise and a few wrong ones, the court must still fit."""
    rng = np.random.default_rng(5)
    first = Camera.behind_baseline(1920, 1080, up=2.5, back=11, focal=1.3)
    second = Camera.behind_baseline(1920, 1080, up=2.5, back=11, focal=1.6, pan=0.06, roll=0.01)
    stands = rng.uniform((-15, 35, 2), (15, 45, 8), (80, 3))
    before = first.project(stands)[0] + rng.normal(0, 0.5, (80, 2))
    after = second.project(stands)[0] + rng.normal(0, 0.5, (80, 2))
    after[:5] += 30
    found = first.turned(before, after)
    assert np.abs(found.project(CLICK_POINTS)[0] - second.project(CLICK_POINTS)[0]).max() < 2
