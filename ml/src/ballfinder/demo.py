"""Makes a pretend match, to practise labeling and to test everything without real footage."""

import json
import subprocess

import numpy as np

from .court import CLICK_POINTS, Camera
from .sessions import ROOT, Session, add
from .synthetic import add_ball, draw_court


def make(
    name: str,
    seed: int = 0,
    clips: int = 6,
    frames: int = 30,
    size: tuple[int, int] = (3840, 2160),
    height: float = 3.0,
    place: str = "indoor",
) -> Session:
    """Each clip gets one ball. The right answers go into answers.json."""
    rng = np.random.default_rng(seed)
    width, tall = size
    camera = Camera.behind_baseline(width, tall, up=height, back=rng.uniform(5.5, 7.5), side=rng.uniform(-0.5, 0.5))
    court = draw_court(camera, width, tall, rng, place)
    ROOT.mkdir(parents=True, exist_ok=True)
    video = ROOT / f"{name}.partial.mp4"
    command = [
        "ffmpeg",
        "-v",
        "error",
        "-y",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "-s",
        f"{width}x{tall}",
        "-r",
        "60",
    ]
    command += ["-i", "-", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "12", "-pix_fmt", "yuv420p", str(video)]
    answers = []
    # Half a second is spare, so the last clip can be cut in full.
    with subprocess.Popen(command, stdin=subprocess.PIPE) as encoder:
        assert encoder.stdin
        for _ in range(clips):
            shown, spots = add_ball([court] * frames, camera, 60, rng, place)
            answers.append([None if s is None else s.round(2).tolist() for s in spots])
            for frame in shown:
                encoder.stdin.write(frame.tobytes())
        for _ in range(30):
            encoder.stdin.write(court.tobytes())
    if encoder.returncode:
        raise RuntimeError("ffmpeg could not make the practice video")
    session = add(video, name, court="drawn", rights="practice", split="train", place=place, light="lamps")
    video.unlink()
    for i, answer in enumerate(answers):
        folder = session.folder / "clips" / f"{round(i * frames / 60 * 1000):08}"
        folder.mkdir(parents=True)
        command = ["ffmpeg", "-v", "error", "-ss", f"{i * frames / 60:.3f}", "-i", str(session.video)]
        command += ["-frames:v", str(frames), "-q:v", "2", "-start_number", "0", str(folder / "%03d.jpg")]
        subprocess.run(command, check=True)
        (folder / "answers.json").write_text(json.dumps(answer))
    (session.folder / "true-clicks.json").write_text(json.dumps(camera.project(CLICK_POINTS)[0].tolist()))
    return session


def grade(session: Session) -> str:
    """Compares a person's practice labels with the right answers."""
    gaps, missed, extra = [], 0, 0
    for clip in session.clips():
        answers = json.loads((clip.folder / "answers.json").read_text())
        for index, label in clip.checked().items():
            truth = answers[index]
            if label["state"] == "ball" and truth:
                gaps.append(np.hypot(label["x"] - truth[0], label["y"] - truth[1]))
            missed += bool(truth) and label["state"] != "ball"
            extra += label["state"] == "ball" and not truth
    if not gaps and not missed and not extra:
        return "Nothing labeled yet."
    typical = f"Your clicks are typically {np.median(gaps):.1f} pixels off. " if gaps else ""
    return f"{typical}You marked {len(gaps)} balls, missed {missed}, and marked {extra} that were not there."
