import json
import subprocess
import threading
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer

import numpy as np
import pytest

from ballfinder import sessions
from ballfinder.labeling import Handler, save_clicks, save_label


@pytest.fixture
def video(tmp_path):
    """Ten silent seconds with two sharp clicks, at 3.0 s and 7.0 s."""
    path = tmp_path / "in.mp4"
    clicks = "aevalsrc='if(between(t,3,3.02)+between(t,7,7.02),sin(2*PI*2500*t),0.001*sin(2*PI*300*t))':d=10"
    command = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=640x360:r=60:d=10", "-f", "lavfi", "-i", clicks]
    subprocess.run([*command, "-pix_fmt", "yuv420p", "-shortest", str(path)], check=True)
    return path


def test_adding_a_video_warns_and_cuts_around_the_hits(data, video):
    session = sessions.add(video, "one", court="c", rights="own", split="train")
    warnings = " ".join(sessions.problems(session.info["video"]))
    assert "not 4K" in warnings and "HDR" not in warnings and "sound" not in warnings
    assert sorted(sessions.hit_times(session.video)[:2]) == pytest.approx([3, 7], abs=0.05)
    assert sessions.pick_clips(session, 2, frames=30) == 2
    for clip, hit in zip(session.clips(), (3, 7), strict=True):
        start = int(clip.name) / 1000
        assert start <= hit + 0.03 <= start + 0.56
        assert len(clip) == 30 and clip.frame(29).shape == (360, 640, 3)
    assert sessions.pick_clips(session, 3, frames=30) == 3, "more clips never overlap the first ones"
    before = {clip.name for clip in session.clips()}
    assert sessions.pick_clips(session, 2, frames=6, at=[9.25, 99]) == 1, "99 s is past the end"
    assert {clip.name for clip in session.clips()} - before == {"00009250"}


def test_a_video_already_in_its_folder_can_be_added(data, video):
    folder = data / "sessions" / "three"
    folder.mkdir(parents=True)
    inside = folder / "My match.mp4"
    inside.write_bytes(video.read_bytes())
    session = sessions.add(inside, "three", court="c", rights="own", split="train")
    assert session.video.name == "video.mp4" and inside.exists() and not session.moving
    with pytest.raises(SystemExit, match="already exists"):
        sessions.add(inside, "three", court="c", rights="own", split="train")


def test_licensed_footage_needs_a_note(data, video):
    with pytest.raises(SystemExit, match="--note"):
        sessions.add(video, "two", court="c", rights="licensed", split="train")
    with pytest.raises(SystemExit, match="--light"):
        sessions.add(video, "two", court="c", rights="own", split="train", place="outdoor")
    for name in ("Bad Name", "../up", ""):
        with pytest.raises(SystemExit):
            sessions.add(video, name, court="c", rights="own", split="train")


def test_labels_are_checked_before_saving(match):
    clip = match.clips()[0]
    save_label(clip, 3, {"state": "ball", "x": 10.123, "y": 20})
    assert clip.labels()[3] == {"state": "ball", "x": 10.12, "y": 20.0, "by": "person"}
    save_label(clip, 3, None)
    assert 3 not in clip.labels()
    for index, label in ((99, {"state": "none"}), (0, {"state": "maybe"}), (0, {"state": "ball", "x": 9999, "y": 0})):
        with pytest.raises(ValueError):
            save_label(clip, index, label)


def test_holding_a_key_loses_no_labels(match):
    """The page then sends the next save before the last one is finished."""
    clip = match.clips()[0]
    clip.save_labels({i: {"state": "none", "by": "model"} for i in range(len(clip))})
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def confirm(index):
        body = {"session": "match", "clip": clip.name, "frame": index % len(clip), "label": {"state": "none"}}
        url = f"http://127.0.0.1:{server.server_port}/api/label"
        request = urllib.request.Request(url, json.dumps(body).encode(), {"content-type": "application/json"})
        return urllib.request.urlopen(request).status

    with ThreadPoolExecutor(8) as pool:
        assert set(pool.map(confirm, range(5 * len(clip)))) == {200}
    server.shutdown()
    assert len(clip.checked()) == len(clip)


def test_court_clicks_must_look_like_a_court(match):
    clicks = json.loads((match.folder / "true-clicks.json").read_text())
    assert save_clicks(match.clips()[0], clicks)["height"] == pytest.approx(match.camera().position[2], abs=0.1)
    with pytest.raises(ValueError):
        save_clicks(match.clips()[0], np.zeros((3, 2)).tolist())
    with pytest.raises(ValueError):
        save_clicks(match.clips()[0], [[0, 0], [1900, 1000], [900, 20], [40, 700]])
    with pytest.raises(ValueError, match="too close together"):  # someone clicked the ball four times
        save_clicks(match.clips()[0], [[690, 362], [692, 364], [694, 365], [691, 366]])


def test_the_list_of_gaps_shows_what_to_film_next(match):
    assert "indoor, over 3 m" in sessions.gaps([match]) or "indoor, 2 to 3 m" in sessions.gaps([match])
    assert len(sessions.gaps([match])) == 5
    match.info["split"] = "test"
    assert len(sessions.gaps([match])) == 6, "test footage does not fill a training gap"


def test_saved_views_are_identical_to_fresh_ones(match):
    clip = match.clips()[0]
    for view in match.clips()[0].views():
        for index in (0, None):
            fresh = clip.view_frame(view, index)
            assert np.array_equal(fresh, clip.view_frame(view, index))
