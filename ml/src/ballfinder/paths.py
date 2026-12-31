"""Links single finds into flight paths. A ball moves smoothly; a spectator or a line judge's shirt does not."""

from dataclasses import dataclass

import numpy as np

SHORTEST = 6  # frames a path must be seen in
LONGEST_GAP = 3  # frames the ball may be hidden, for example behind the net tape
SLOWEST = (
    1.5  # pixels per frame, at 1920 wide and 60 frames a second. Slower things are lights, logos and balls at rest
)


@dataclass
class Path:
    spots: dict[int, tuple[float, float, float]]  # frame: x, y, how sure

    @property
    def worth(self) -> float:
        frames = sorted(self.spots)
        missed = frames[-1] - frames[0] + 1 - len(frames)
        return sum(s[2] for s in self.spots.values()) - missed


def link(
    finds: list[list[tuple[float, float, float]]], width: int, fps: float = 60
) -> dict[int, tuple[float, float, float]]:
    """`finds` holds every possible ball in each frame. Returns the frames that lie on a believable path.

    A racket hit ends one path and starts another, so several paths may follow each other.
    """
    unit = width / 1920
    pace = unit * 60 / fps  # with fewer frames a second, the ball moves further from one to the next
    frames = [np.array(f, float).reshape(-1, 3) for f in finds]
    paths = []
    for start in range(len(frames) - 2):
        a, b, c = frames[start : start + 3]
        if not (len(a) and len(b) and len(c)):
            continue
        step = b[None, :, :2] - a[:, None, :2]
        speed = np.linalg.norm(step, axis=2)
        for i, j in zip(*np.where((speed > SLOWEST * pace) & (speed < 90 * pace)), strict=True):
            off = np.linalg.norm(c[:, :2] - (b[j, :2] + step[i, j]), axis=1)
            k = int(off.argmin())
            if off[k] < _slack(speed[i, j], unit):
                spots = {start: tuple(a[i]), start + 1: tuple(b[j]), start + 2: tuple(c[k])}
                _extend(spots, frames, unit)
                if len(spots) >= SHORTEST and _travels(spots, pace):
                    paths.append(Path(spots))
    chosen: dict[int, tuple[float, float, float]] = {}
    for path in sorted(paths, key=lambda p: -p.worth):
        inside = range(min(path.spots), max(path.spots) + 1)
        taken = sum(f in chosen for f in inside)
        if taken <= 1 and path.worth > SHORTEST / 2:
            chosen |= {f: tuple(map(float, s)) for f, s in path.spots.items() if f not in chosen}
    return dict(sorted(chosen.items()))


def _slack(speed: float, unit: float) -> float:
    return 2.5 * unit + 0.12 * speed


def _extend(spots: dict, frames: list[np.ndarray], unit: float) -> None:
    for way in (1, -1):
        gap = 1
        while gap <= LONGEST_GAP + 1:
            last = max(spots) if way == 1 else min(spots)
            frame = last + way * gap
            if not 0 <= frame < len(frames):
                break
            near = sorted(spots, key=lambda f: abs(f - last))[:6]
            # Gravity bends the path, but a bend measured from shaky points overshoots. So try a straight line too.
            guesses = [_ahead(spots, near[:4], last, way * gap, 1)]
            if len(near) >= 5:
                guesses.append(_ahead(spots, near, last, way * gap, 2))
            if len(frames[frame]):
                off = np.min([np.linalg.norm(frames[frame][:, :2] - spot, axis=1) for spot, _ in guesses], axis=0)
                k = int(off.argmin())
                if off[k] < _slack(guesses[0][1], unit) * (1 + 0.3 * (gap - 1)):
                    spots[frame] = tuple(frames[frame][k])
                    gap = 1
                    continue
            gap += 1


def _ahead(spots: dict, frames: list[int], last: int, step: int, bend: int) -> tuple[np.ndarray, float]:
    """Where the ball should be `step` frames after `last`, and how fast it moves."""
    known = np.array([spots[f][:2] for f in frames])
    shape = np.polynomial.polynomial.polyfit(np.array(frames) - last, known, bend)
    return sum(shape[k] * step**k for k in range(bend + 1)), float(np.linalg.norm(shape[1]))


def _travels(spots: dict, pace: float) -> bool:
    """It gets somewhere, instead of trembling around one place."""
    ends = np.array([spots[min(spots)][:2], spots[max(spots)][:2]])
    return float(np.linalg.norm(ends[1] - ends[0])) > SLOWEST * pace * (max(spots) - min(spots))
