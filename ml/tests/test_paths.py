import numpy as np

from ballfinder.paths import link


def crowd(rng, count=20):
    return [(float(x), float(y), float(s)) for x, y, s in rng.uniform((0, 0, 0.5), (1920, 400, 1), (count, 3))]


def test_a_flight_is_found_among_many_false_spots():
    rng = np.random.default_rng(0)
    truth = {i: (400 + 14 * i, 300 - 9 * i + 0.25 * i * i) for i in range(30)}
    finds = [[*crowd(rng), *([(*truth[i], 0.8)] if i not in (11, 12) else [])] for i in range(30)]
    found = link(finds, 1920)
    right = [i for i, spot in found.items() if np.hypot(spot[0] - truth[i][0], spot[1] - truth[i][1]) < 4]
    assert len(right) >= 26 and len(found) - len(right) <= 1


def test_a_bounce_is_followed_to_both_sides():
    truth = {i: (500 + 6 * i, 200 + 12 * i if i < 15 else 380 - 8 * (i - 15)) for i in range(30)}
    found = link([[(*truth[i], 0.9)] for i in range(30)], 1920)
    assert len(found) >= 27


def test_things_that_stand_still_or_jump_around_are_no_ball():
    rng = np.random.default_rng(1)
    still = [[(700 + rng.normal(0, 0.5), 300 + rng.normal(0, 0.5), 0.99)] for _ in range(30)]
    assert link(still, 1920) == {}
    assert link([crowd(rng, 6) for _ in range(30)], 1920) == {}
    assert link([[] for _ in range(30)], 1920) == {}
    assert link([], 1920) == {}


def test_a_fast_ball_filmed_at_30_frames_a_second_is_followed():
    truth = [[(100 + 110 * i, 300 + 5 * i, 0.9)] for i in range(12)]
    assert len(link(truth, 1920, fps=30)) == 12
    assert link(truth, 1920) == {}, "at 60 frames a second this would be faster than any serve"
