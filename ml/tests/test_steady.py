import subprocess

import cv2
import numpy as np
import pytest

from ballfinder import sessions, steady
from ballfinder.court import CLICK_POINTS, Camera
from ballfinder.labeling import save_clicks
from ballfinder.synthetic import draw_court

SIZE = (1280, 720)


@pytest.fixture(scope="module")
def scene():
    """A drawn court with a detailed crowd around it, and where the four court points are."""
    rng = np.random.default_rng(3)
    camera = Camera.behind_baseline(*SIZE, up=3.0)
    picture = draw_court(camera, *SIZE, rng, "outdoor")
    for x, y in rng.uniform((0, 0), SIZE, (700, 2)).astype(int):
        color = tuple(int(c) for c in rng.integers(0, 255, 3))
        cv2.rectangle(picture, (x, y), (x + int(rng.integers(3, 14)), y + int(rng.integers(3, 14))), color, -1)
    return picture, camera.project(CLICK_POINTS)[0]


def turned(picture, step):
    """What the camera sees after turning and zooming a little."""
    zoom = 1 + 0.0015 * step
    matrix = np.array([[zoom, 0, -1.5 * step], [0, zoom, -0.4 * step], [0, 0, 1]])
    return cv2.warpPerspective(picture, matrix, SIZE, borderMode=cv2.BORDER_REPLICATE), matrix


def test_a_moving_clip_is_held_still_and_a_cut_is_refused(scene):
    picture, _ = scene
    frames = [turned(picture, step)[0] for step in range(9)]
    held, moved = steady.hold_still(frames)
    assert moved > 5
    inside = (slice(60, -60), slice(60, -60))
    before = np.abs(frames[0][inside].astype(int) - frames[4][inside]).mean()
    after = np.abs(held[0][inside].astype(int) - held[4][inside]).mean()
    assert after < before / 3
    jump = [*frames[:5], *(turned(picture, step)[0] for step in range(40, 44))]
    assert steady.hold_still(jump) is None, "the same court, but the video was cut"
    other = np.random.default_rng(1).integers(0, 255, picture.shape, np.uint8)
    assert steady.hold_still([*frames[:5], other]) is None


def test_the_court_is_marked_once_and_found_in_every_clip(data, tmp_path, scene):
    picture, truth = scene
    video = tmp_path / "moving.mp4"
    command = ["ffmpeg", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", "1280x720", "-r", "60", "-i", "-"]
    steps = [min(i, 180 - i) / 1.5 for i in range(180)]
    raw = b"".join(turned(picture, step)[0].tobytes() for step in steps)
    subprocess.run([*command, "-crf", "14", "-pix_fmt", "yuv420p", str(video)], input=raw, check=True)

    session = sessions.add(video, "moving", court="c", rights="own", split="train")
    assert session.moving
    assert sessions.pick_clips(session, 3, frames=12) == 3

    def court(clip):
        middle = round(int(clip.name) / 1000 * 60) + 6
        return steady.move(truth, turned(picture, steps[middle])[1])

    clips = session.clips()
    save_clicks(clips[0], court(clips[0]).tolist())
    for clip in sessions.open_session("moving").clips():
        found = clip.camera().project(CLICK_POINTS)[0]
        assert np.abs(found - court(clip)).max() < 4
        assert clip.camera().position[2] == pytest.approx(3.0, abs=0.4)


def test_a_logo_on_top_of_the_video_is_ignored(scene):
    """It never moves on the screen, so counting it would say that the camera never moved."""
    picture, _ = scene
    frames = [turned(picture, step)[0] for step in (0, 7, 15, 22, 30, 38, 46, 55)]
    for frame in frames:
        cv2.putText(frame, "SOME CHANNEL", (900, 690), cv2.FONT_HERSHEY_DUPLEX, 1.4, (220, 220, 220), 3, cv2.LINE_AA)
    use = steady.overlay(frames)
    assert use[675, 1000] == 0 and (use == 0).mean() < 0.15
    found = steady.change(steady.landmarks(frames[7], use), steady.landmarks(frames[0], use))
    expected = np.linalg.inv(turned(picture, 55)[1])
    assert steady.largest_shift(np.linalg.inv(expected) @ found.matrix, *SIZE) < 3
