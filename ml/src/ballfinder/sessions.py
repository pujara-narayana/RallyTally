"""Footage on disk. Everything lives in ml/data, which git ignores.

data/sessions/<name>/session.json     where it came from, and which group it belongs to
data/sessions/<name>/video.mov        the original file
data/sessions/<name>/clips/<ms>/      half-second clips: 000.jpg, 001.jpg, ... and labels.json
data/sessions/<name>/reference.jpg    only for a moving camera: the picture all clips are lined up with
data/sessions/<name>/overlay.png      only for a moving camera: black where a logo covers the video
"""

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from . import steady
from .court import Camera, View, views

ROOT = Path(os.environ.get("BALLFINDER_DATA", Path(__file__).parents[2] / "data"))

# The app is free and open source, so anyone may copy the finished model. What matters is whether the owner agreed.
# own: you filmed it and everyone agreed.
# licensed: the owner allows any reuse, such as CC BY or written permission.
# noncommercial: the owner allows reuse that makes no money, such as CC BY-NC. The model then needs that limit too.
# private: nobody agreed. For your own experiments; the model is not exported for the app.
# practice: made by `ballfinder demo`. Never used for training.
RIGHTS = ("own", "licensed", "noncommercial", "private", "practice")
PLACES = ("indoor", "outdoor")
LIGHTS = ("lamps", "cloudy", "sunny", "shadows")  # shadows: part of the court in sun, part in shade
SPLITS = ("train", "val", "test")
STATES = ("ball", "unseen", "none")


@dataclass
class Clip:
    session: "Session"
    folder: Path

    @property
    def name(self) -> str:
        return self.folder.name

    def __len__(self) -> int:
        return len(list(self.folder.glob("[0-9][0-9][0-9].jpg")))

    def frame(self, index: int) -> np.ndarray:
        return _read(self.folder / f"{index:03}.jpg")

    def labels(self) -> dict[int, dict]:
        path = self.folder / "labels.json"
        return {int(k): v for k, v in json.loads(path.read_text()).items()} if path.exists() else {}

    def checked(self) -> dict[int, dict]:
        """Only what a person confirmed. The model's own guesses never count."""
        return {k: v for k, v in self.labels().items() if v["by"] == "person"}

    def save_labels(self, labels: dict[int, dict]) -> None:
        _write_json(self.folder / "labels.json", {str(k): labels[k] for k in sorted(labels)})

    def camera(self) -> Camera | None:
        """None until someone has clicked the four court points."""
        camera = self.session.camera()
        if camera is None or not self.session.moving:
            return camera
        # The clicks were made on one clip. From there to the reference picture, and on to this clip.
        here, there = self._landmarks(), Clip(self.session, self.session.marked_on)._landmarks()
        return camera.turned(there[:, :2], there[:, 2:]).turned(here[:, 2:], here[:, :2])

    def views(self) -> tuple[View, View] | None:
        camera = self.camera()
        return views(camera, *self.session.size) if camera else None

    def _landmarks(self) -> np.ndarray:
        """Things that stand still, one per row: x, y in this clip, then x, y in the reference picture."""
        return np.array(json.loads((self.folder / "position.json").read_text())["landmarks"])

    def view_frame(self, view: View, index: int | None) -> np.ndarray:
        """One frame cut to a view, kept on disk because reading 4K pictures is slow.

        With index None: the same view with the moving ball averaged away.
        """
        key = f"{view.name}-{view.x:.1f}-{view.y:.1f}-{view.scale:.4f}"
        path = self.folder / "cache" / key / ("empty.png" if index is None else f"{index:03}.png")
        if path.exists():
            return _read(path)
        if index is None:
            picks = np.linspace(0, len(self) - 1, min(15, len(self))).round().astype(int)
            image = np.median([self.view_frame(view, int(i)) for i in picks], axis=0).astype(np.uint8)
        else:
            image = view.cut(self.frame(index))
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_name(f"{os.getpid()}-{path.name}")
        # Lossless: compressed copies hide noise, which made models look better than they are on fresh pictures.
        cv2.imwrite(str(partial), image, [cv2.IMWRITE_PNG_COMPRESSION, 1])
        partial.replace(path)
        return image


class Session:
    def __init__(self, folder: Path):
        self.folder = folder
        self.info = json.loads((folder / "session.json").read_text())

    @property
    def name(self) -> str:
        return self.folder.name

    @property
    def video(self) -> Path:
        return next(self.folder.glob("video.*"))

    @property
    def size(self) -> tuple[int, int]:
        return self.info["video"]["width"], self.info["video"]["height"]

    def save(self) -> None:
        _write_json(self.folder / "session.json", self.info)

    def clips(self) -> list[Clip]:
        return [Clip(self, folder) for folder in sorted((self.folder / "clips").glob("*")) if folder.is_dir()]

    @property
    def place(self) -> str | None:
        return self.info.get("place")

    @property
    def moving(self) -> bool:
        return self.info.get("moving", False)

    @property
    def marked_on(self) -> Path:
        """The clip the court was clicked on. Only matters for a moving camera."""
        return self.folder / "clips" / self.info["marked_on"]

    def camera(self) -> Camera | None:
        """None until someone has clicked the four court points. If the camera moves, ask the clip instead."""
        clicks = self.info.get("clicks")
        return Camera.from_clicks(np.array(clicks), *self.size)[0] if clicks else None


def height_group(session: Session) -> str:
    camera = session.camera()
    if camera is None:
        return "court not marked"
    up = camera.position[2]
    return "under 2 m" if up < 2 else "2 to 3 m" if up < 3 else "over 3 m"


HEIGHT_GROUPS = ("under 2 m", "2 to 3 m", "over 3 m")


def gaps(sessions: list[Session]) -> list[str]:
    """Combinations of place and camera height that no training session covers yet."""
    covered = {(s.place, height_group(s)) for s in sessions if s.info["split"] == "train"}
    return [f"{place}, {height}" for place in PLACES for height in HEIGHT_GROUPS if (place, height) not in covered]


def all_sessions() -> list[Session]:
    return [Session(path.parent) for path in sorted((ROOT / "sessions").glob("*/session.json"))]


def open_session(name: str) -> Session:
    for session in all_sessions():
        if session.name == name:
            return session
    raise SystemExit(f"No session called {name!r}. Known: {', '.join(s.name for s in all_sessions()) or 'none yet'}")


def probe(video: Path) -> dict:
    command = ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(video)]
    found = json.loads(subprocess.run(command, check=True, capture_output=True, text=True).stdout)
    stream = next((s for s in found["streams"] if s["codec_type"] == "video"), None)
    if stream is None:
        raise SystemExit(f"{video} has no picture")
    width, height = stream["width"], stream["height"]
    turn = next((abs(d["rotation"]) for d in stream.get("side_data_list", []) if "rotation" in d), 0)
    if turn % 180 == 90:
        width, height = height, width
    top, bottom = map(int, stream["avg_frame_rate"].split("/"))
    return {
        "width": width,
        "height": height,
        "fps": round(top / bottom, 3),
        "seconds": round(float(found["format"]["duration"]), 2),
        "hdr": stream.get("color_transfer") in ("arib-std-b67", "smpte2084"),
        "sound": any(s["codec_type"] == "audio" for s in found["streams"]),
    }


def problems(video: dict) -> list[str]:
    found = []
    if min(video["width"], video["height"]) < 2160:
        found.append(f"It is {video['width']}x{video['height']}, not 4K: usable, but the far ball will be very small.")
    if video["width"] < video["height"]:
        found.append("It was filmed upright. Turn the phone sideways.")
    if video["fps"] < 50:
        found.append(
            f"It has {video['fps']} frames a second, not 60: usable, but the ball moves twice as far each frame."
        )
    if video["hdr"]:
        found.append("It is HDR, so colors will look washed out. Turn off HDR Video in the camera settings.")
    if not video["sound"]:
        found.append("It has no sound, so clips are picked evenly instead of around hits.")
    return found


def add(
    video: Path,
    name: str,
    court: str,
    rights: str,
    split: str,
    place: str = "indoor",
    light: str | None = None,
    note: str = "",
) -> Session:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", name):
        raise SystemExit("Use only lowercase letters, numbers and dashes in the name, like 2027-01-10-club-a")
    if rights in ("licensed", "noncommercial") and not note:
        raise SystemExit(f"For {rights} footage, use --note to record the link and the license or permission.")
    if light is None and place == "outdoor":
        raise SystemExit(f"For outdoor footage, add --light: {', '.join(LIGHTS)}")
    folder = ROOT / "sessions" / name
    # A folder that holds nothing but this video is fine: someone put it there by hand.
    others = [p for p in folder.glob("*") if p.name != ".DS_Store" and p.resolve() != video.resolve()]
    if others or (folder.exists() and video.resolve().parent != folder.resolve()):
        raise SystemExit(f"{name} already exists")
    details = probe(video)
    folder.mkdir(parents=True, exist_ok=True)
    # On a Mac this shares the disk space with the original instead of using it twice.
    target = folder / f"video{video.suffix.lower()}"
    if target.resolve() != video.resolve() and (
        subprocess.run(["cp", "-c", str(video), str(target)], capture_output=True).returncode
    ):
        shutil.copy2(video, target)
    info = {"court": court, "place": place, "light": light or "lamps", "rights": rights, "split": split, "note": note}
    info |= {"video": details, "moving": False, "clicks": None}
    samples = _spread_out(target, details)
    if len(samples) > 1:
        reference, info["moving"] = steady.best_reference(samples)
        if info["moving"]:
            use = steady.overlay(samples)
            reference, _ = steady.best_reference(samples, use)
            cv2.imwrite(str(folder / "overlay.png"), use)
            cv2.imwrite(str(folder / "reference.jpg"), samples[reference], [cv2.IMWRITE_JPEG_QUALITY, 95])
    _write_json(folder / "session.json", info)
    return Session(folder)


def _spread_out(video: Path, details: dict, count: int = 12) -> list[np.ndarray]:
    """A few pictures from the whole video."""
    times = np.linspace(0, details["seconds"], count + 2)[1:-1]
    return [frame for t in times for frame in read(video, t, 1, details)]


def read(video: Path, start: float, count: int, details: dict) -> list[np.ndarray]:
    width, height = details["width"], details["height"]
    command = ["ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-i", str(video), "-frames:v", str(count)]
    command += ["-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    raw = subprocess.run(command, check=True, capture_output=True).stdout
    pictures = len(raw) // (width * height * 3)
    return list(np.frombuffer(raw[: pictures * width * height * 3], np.uint8).reshape(pictures, height, width, 3))


def _cut_steady(
    session: Session, start: float, frames: int, reference: steady.Landmarks, use: np.ndarray, folder: Path
) -> bool:
    """Cuts one clip from a moving camera. False if this moment cannot be used."""
    pictures = read(session.video, start, frames, session.info["video"])
    held = steady.hold_still(pictures, use) if len(pictures) == frames else None
    # After a big move the ball may be outside the picture the clip is held to.
    if held is None or held[1] > 0.12 * session.size[0]:
        return False
    found = steady.change(steady.landmarks(pictures[frames // 2], use), reference)
    # Too little in common with the reference means it is not filming the court, as with the handshake at the end.
    if found is None or steady.overlap(found.matrix, *session.size) < 0.5:
        return False
    folder.mkdir(parents=True)
    for i, picture in enumerate(held[0]):
        cv2.imwrite(str(folder / f"{i:03}.jpg"), picture, [cv2.IMWRITE_JPEG_QUALITY, 95])
    some = np.linspace(0, len(found.before) - 1, min(200, len(found.before))).astype(int)
    marks = np.hstack([found.before, found.after])[some].round(2).tolist()
    _write_json(folder / "position.json", {"moved_px": round(held[1], 1), "landmarks": marks})
    return True


def hit_times(video: Path) -> np.ndarray:
    """Moments with a short, sharp sound, loudest first. Most are racket hits."""
    rate, window = 8000, 80
    command = ["ffmpeg", "-v", "error", "-i", str(video), "-vn", "-ac", "1", "-ar", str(rate)]
    command += ["-af", "highpass=f=1000", "-f", "f32le", "-"]
    sound = np.frombuffer(subprocess.run(command, check=True, capture_output=True).stdout, np.float32)
    count = len(sound) // window
    if count < 100:
        return np.array([])
    loud = np.sqrt((sound[: count * window].reshape(count, window) ** 2).mean(1))
    before = np.convolve(loud, np.ones(20) / 20)[:count]
    jump = loud - np.concatenate([np.full(2, before[0]), before[:-2]])
    # Well above the hum of the hall, and not tiny next to the loudest hit.
    enough = max(10 * np.median(np.abs(jump)), 0.02 * jump.max())
    times: list[float] = []
    for i in np.argsort(-jump)[: count // 20]:
        t = i * window / rate
        if jump[i] > enough and all(abs(t - other) > 1 for other in times):
            times.append(t)
    return np.array(times)


def pick_clips(session: Session, count: int, frames: int, seed: int = 0, at: list[float] | None = None) -> int:
    """Cuts short clips around hits, spread over the whole match. Or exactly at the seconds in `at`."""
    rng = np.random.default_rng(seed)
    video = session.info["video"]
    length, last = frames / video["fps"], video["seconds"] - frames / video["fps"] - 0.1
    if last <= 0:
        raise SystemExit("The video is too short")
    if at:
        starts = np.array([t for t in at if 0 <= t <= last])
    else:
        hits = hit_times(session.video) if video["sound"] else np.array([])
        starts = hits[: count * 4] - rng.uniform(0, length, len(hits[: count * 4]))
        starts = rng.permutation(starts[(starts >= 0) & (starts <= last)])
        # Evenly spaced moments fill up whatever the hits do not.
        starts = np.concatenate([starts, rng.permutation(np.linspace(0, last, count * 2 + 2)[1:-1])])
    taken = [int(c.name) / 1000 for c in session.clips()]
    reference = use = None
    if session.moving:
        use = cv2.imread(str(session.folder / "overlay.png"), cv2.IMREAD_GRAYSCALE)
        reference = steady.landmarks(_read(session.folder / "reference.jpg"), use)
    made = 0
    for start in starts:
        if made == count:
            break
        if any(abs(start - other) < length for other in taken):
            continue
        folder = session.folder / "clips" / f"{round(start * 1000):08}"
        if reference is not None:
            if not _cut_steady(session, start, frames, reference, use, folder):
                continue
        else:
            folder.mkdir(parents=True)
            command = ["ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-i", str(session.video)]
            command += ["-frames:v", str(frames), "-q:v", "2", "-start_number", "0", str(folder / "%03d.jpg")]
            subprocess.run(command, check=True)
        taken.append(start)
        made += 1
    return made


def _read(path: Path) -> np.ndarray:
    image = cv2.imread(str(path))
    if image is None:
        raise FileNotFoundError(path)
    return image


def _write_json(path: Path, value: dict) -> None:
    partial = path.with_suffix(".partial")
    partial.write_text(json.dumps(value, indent=1))
    partial.replace(path)
