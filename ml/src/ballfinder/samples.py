"""Turns footage into training samples: three frames cut to one patch, and where the ball is in each."""

from dataclasses import dataclass, replace

import cv2
import numpy as np
import torch
from torch.utils.data import DataLoader, Dataset, Sampler

from .court import Camera, View, views
from .model import FRAMES
from .sessions import PLACES, Clip, Session
from .synthetic import add_ball, draw_court

PATCH = (512, 288)  # width, height
SPREAD = 1.5  # size of the target spot, in heatmap pixels

Spot = np.ndarray | None  # where the ball is, or None for no ball
UNKNOWN = "unknown"  # in play but not visible: the model is neither rewarded nor punished


@dataclass
class Moment:
    """Three frames in a row that a person has checked."""

    clip: Clip
    view: View
    start: int
    spots: list[Spot | str]


@dataclass
class Backdrop:
    """A clip whose own ball can be averaged away, to fly a made-up one through."""

    clip: Clip
    view: View
    camera: Camera


def through(camera: Camera, view: View) -> Camera:
    """The same camera, as if it filmed only this view."""
    x, y = view.to_view(np.array(camera.center))
    return replace(camera, focal=camera.focal / view.scale, center=(float(x), float(y)))


def moments(sessions: list[Session]) -> list[Moment]:
    found = []
    for session in sessions:
        for clip in session.clips():
            both = clip.views()
            if both is None:
                continue
            labels = clip.checked()
            for start in range(len(clip) - FRAMES + 1):
                three = [labels.get(start + i) for i in range(FRAMES)]
                if any(label is None for label in three):
                    continue
                for view in both:
                    spots = [_spot(label, view) for label in three]
                    if view.name == "whole" or any(isinstance(s, np.ndarray) for s in spots) or start % 5 == 0:
                        found.append(Moment(clip, view, start, spots))
    return found


def _spot(label: dict, view: View) -> Spot | str:
    if label["state"] == "unseen":
        return UNKNOWN
    if label["state"] == "none":
        return None
    point = np.array([label["x"], label["y"]])
    return view.to_view(point) if view.contains(point) else None


def backdrops(sessions: list[Session]) -> list[Backdrop]:
    return [
        Backdrop(clip, view, through(clip.camera(), view))
        for session in sessions
        if session.info["clicks"]
        for clip in session.clips()
        for view in clip.views()
    ]


class Samples(Dataset):
    """Index below len(moments): a real one. Above: a made-up ball, on a real court if there is one."""

    def __init__(self, real: list[Moment], empty: list[Backdrop], made_up: int, stride: int, augment: bool = True):
        self.real, self.empty, self.made_up = real, empty, made_up
        self.stride, self.augment = stride, augment
        self.round = 0

    def __len__(self) -> int:
        return len(self.real) + self.made_up

    def __getitem__(self, index: int) -> tuple[np.ndarray, np.ndarray, np.ndarray, int]:
        # Without augmentation the same index always gives the same sample, so scores can be compared.
        rng = np.random.default_rng([index, self.round] if self.augment else [index, 999])
        if index < len(self.real):
            moment = self.real[index]
            frames = [moment.clip.view_frame(moment.view, moment.start + i) for i in range(FRAMES)]
            spots = moment.spots
        else:
            frames, spots = self._made_up(rng)
        frames, spots = _patch(frames, spots, rng)
        if self.augment:
            frames, spots = _vary(frames, spots, rng)
        target, counts = _target(spots, self.stride)
        return stack(frames), target, counts, index

    def _made_up(self, rng: np.random.Generator) -> tuple[list[np.ndarray], list[Spot]]:
        # Sometimes on a drawn court, so one real court cannot be learned by heart.
        if self.empty and rng.random() < 0.8:
            backdrop = self.empty[rng.integers(len(self.empty))]
            image, camera = backdrop.clip.view_frame(backdrop.view, None), backdrop.camera
            about = backdrop.clip.session.info
            # Under lamps the shutter is slow outdoors too, so the ball smears as it does indoors.
            place, fps = "indoor" if about.get("light") == "lamps" else about.get("place"), about["video"]["fps"]
        else:
            size, place = (1920, 1080), str(rng.choice(PLACES))
            fps = rng.choice([60, 60, 60, 30])  # some videos from other people have only 30
            full = Camera.anywhere(rng, *size)
            view = views(full, *size)[rng.integers(2)]
            camera = through(full, view)
            image = draw_court(camera, view.width, view.height, rng, place)
        if rng.random() < 0.1:
            frames, spots = [image.copy() for _ in range(FRAMES)], [None] * FRAMES
        else:
            for _ in range(8):  # most flights cross the view; try again if this one does not
                frames, spots = add_ball([image] * FRAMES, camera, fps, rng, place)
                if any(s is not None for s in spots):
                    break
        grain = rng.uniform(1, 5)
        frames = [np.clip(f + rng.normal(0, grain, f.shape), 0, 255).astype(np.uint8) for f in frames]
        return frames, spots


def stack(frames: list[np.ndarray]) -> np.ndarray:
    """The exact input the app must copy: RGB, oldest frame first."""
    return np.ascontiguousarray(np.concatenate([frame[..., ::-1] for frame in frames], axis=2).transpose(2, 0, 1))


def to_model(stacked: np.ndarray, where: torch.device) -> torch.Tensor:
    """0-255 becomes 0-1. The app must do this too."""
    return torch.from_numpy(stacked).to(where).float() / 255


def batches(data: Dataset, size: int, workers: int, sampler: Sampler | None = None) -> DataLoader:
    # Plain arrays, not tensors: on a Mac, tensors sent between processes leave helpers behind that block the exit.
    return DataLoader(
        data, size, sampler=sampler, num_workers=workers, collate_fn=_together, drop_last=sampler is not None
    )


def _together(samples: list[tuple]) -> tuple[np.ndarray, ...]:
    return tuple(np.stack(column) for column in zip(*samples, strict=True))


def _patch(frames: list[np.ndarray], spots: list, rng: np.random.Generator) -> tuple[list[np.ndarray], list]:
    height, width = frames[0].shape[:2]
    known = [s for s in spots if isinstance(s, np.ndarray)]
    if known and rng.random() < 0.85:
        x, y = known[rng.integers(len(known))] - rng.uniform(0.1, 0.9, 2) * PATCH
    else:
        x, y = rng.uniform(0, (width - PATCH[0] + 1, height - PATCH[1] + 1))
    left = int(np.clip(x, 0, width - PATCH[0]))
    top = int(np.clip(y, 0, height - PATCH[1]))
    cut = [frame[top : top + PATCH[1], left : left + PATCH[0]] for frame in frames]
    moved = []
    for spot in spots:
        if isinstance(spot, np.ndarray):
            spot = spot - (left, top)
            if not (0 <= spot[0] < PATCH[0] and 0 <= spot[1] < PATCH[1]):
                spot = None
        moved.append(spot)
    return cut, moved


def _vary(frames: list[np.ndarray], spots: list, rng: np.random.Generator) -> tuple[list[np.ndarray], list]:
    """Mirrors, and changes the light from dim hall to bright sun. All three frames change the same way."""
    if rng.random() < 0.5:
        frames = [frame[:, ::-1] for frame in frames]
        spots = [np.array([PATCH[0] - s[0], s[1]]) if isinstance(s, np.ndarray) else s for s in spots]
    gain, lift, curve = rng.uniform(0.5, 1.5), rng.uniform(-20, 20), np.exp(rng.uniform(-0.4, 0.4))
    tint, gray = rng.uniform(0.88, 1.12, 3), rng.uniform(-0.3, 0.3)
    light = _shade(rng) if rng.random() < 0.25 else 1.0
    soften = rng.uniform(0.3, 0.9) if rng.random() < 0.25 else 0
    result = []
    for frame in frames:
        image = frame.astype(np.float32)
        image += (image.mean(2, keepdims=True) - image) * gray
        image = 255 * (np.clip(image, 0, 255) / 255) ** curve * light * gain * tint + lift
        if soften:
            image = cv2.GaussianBlur(image, (0, 0), soften)
        result.append(np.clip(image, 0, 255).astype(np.uint8))
    return result, spots


def _shade(rng: np.random.Generator) -> np.ndarray:
    """A straight shadow edge across the patch, sharp or soft."""
    angle, width = rng.uniform(0, 2 * np.pi), rng.uniform(1, 40)
    ys, xs = np.mgrid[0 : PATCH[1], 0 : PATCH[0]].astype(np.float32)
    across = (xs - rng.uniform(0, PATCH[0])) * np.cos(angle) + (ys - rng.uniform(0, PATCH[1])) * np.sin(angle)
    return 1 - rng.uniform(0.3, 0.65) * np.clip(across / width + 0.5, 0, 1)[..., None]


def _target(spots: list, stride: int) -> tuple[np.ndarray, np.ndarray]:
    width, height = PATCH[0] // stride, PATCH[1] // stride
    ys, xs = np.mgrid[0:height, 0:width] + 0.5
    maps = np.zeros((FRAMES, height, width), np.float32)
    for i, spot in enumerate(spots):
        if isinstance(spot, np.ndarray):
            x, y = spot / stride
            maps[i] = np.exp(-((xs - x) ** 2 + (ys - y) ** 2) / (2 * SPREAD**2))
    return maps, np.array([0 if isinstance(s, str) else 1 for s in spots], np.float32)
