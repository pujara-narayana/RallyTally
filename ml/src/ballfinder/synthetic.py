"""Computer-generated balls: real flight paths, seen through the same camera, added to a picture.

They give the model unlimited practice with exact answers before it sees hand-labeled frames.
"""

import cv2
import numpy as np

from .court import BALL_DIAMETER, HALF_WIDTH, LENGTH, NET_HEIGHT, NET_POST_X, NET_Y, Camera

GRAVITY = 9.81
DRAG = 0.55 * 1.2 * np.pi * (BALL_DIAMETER / 2) ** 2 / (2 * 0.058)  # per metre, for a 58 g ball


def flight(rng: np.random.Generator, seconds: float, step: float = 1 / 960) -> np.ndarray:
    """Positions of a ball in play, one per time step. Starts at a random moment of a random shot."""
    toward_far = rng.random() < 0.5
    y = rng.uniform(-1.5, NET_Y - 2)
    start = np.array([rng.uniform(-HALF_WIDTH, HALF_WIDTH), y, rng.uniform(0.3, 2.6)])
    target = np.array([rng.uniform(-HALF_WIDTH, HALF_WIDTH), rng.uniform(NET_Y + 3, LENGTH + 1), 0])
    if not toward_far:
        start[1], target[1] = LENGTH - start[1], LENGTH - target[1]
    distance = np.hypot(*(target - start)[:2])
    travel = distance / rng.uniform(13, 42)
    velocity = (target - start) / travel
    velocity[2] += GRAVITY * travel / 2

    skip = rng.uniform(0, 1.2 * travel)
    position, path = start, []
    for i in range(int((skip + seconds) / step) + 1):
        if i * step >= skip:
            path.append(position)
        speed = np.linalg.norm(velocity)
        velocity = velocity - step * (DRAG * speed * velocity + np.array([0, 0, GRAVITY]))
        position = position + step * velocity
        if position[2] < BALL_DIAMETER / 2 and velocity[2] < 0:
            position = np.array([position[0], position[1], BALL_DIAMETER / 2])
            velocity = velocity * np.array([0.7, 0.7, -0.75])
    return np.array(path[: round(seconds / step)])


def draw_ball(frame: np.ndarray, camera: Camera, path: np.ndarray, color: np.ndarray) -> np.ndarray | None:
    """Draws the ball smeared along `path`, the way one exposure sees it. Changes `frame`.

    Returns the middle of the smear, or None when the ball is outside the picture.
    """
    spots, depth = camera.project(path)
    if depth.min() < 0.5:
        return None
    radius = camera.focal * BALL_DIAMETER / 2 / depth
    middle = spots[len(spots) // 2]
    height, width = frame.shape[:2]
    if not (0 <= middle[0] < width and 0 <= middle[1] < height):
        return None

    pad = radius.max() + 3
    left, top = np.maximum(np.floor(spots.min(0) - pad), 0).astype(int)
    right, bottom = np.minimum(np.ceil(spots.max(0) + pad), (width, height)).astype(int)
    if right - left < 2 or bottom - top < 2:
        return None
    ys, xs = np.mgrid[top:bottom, left:right] + 0.5
    cover = np.zeros(xs.shape)
    # Enough steps that the smear has no gaps.
    count = max(1, min(len(spots), int(np.ptp(spots, 0).max() / max(radius.min(), 0.5)) * 2 + 1))
    for i in np.linspace(0, len(spots) - 1, count).round().astype(int):
        gap = np.hypot(xs - spots[i, 0], ys - spots[i, 1])
        seen = 0.55 if camera.behind_net(path[i])[0] else 1.0
        cover += seen * np.clip(radius[i] - gap + 0.5, 0, 1)
    cover = np.clip(cover / count, 0, 1)[..., None]
    # Lit from above: the lower half is darker.
    shade = 1 - 0.35 * np.clip((ys - spots[:, 1].mean()) / (2 * radius.max()) + 0.5, 0, 1)[..., None]
    patch = frame[top:bottom, left:right]
    patch[:] = np.round(patch * (1 - cover) + color * shade * cover).astype(np.uint8)
    return middle


# How long the shutter stays open, as a fraction of a second. Bright sun freezes the ball; hall lights smear it.
SHUTTERS = {"indoor": (60, 120, 250, 500, 1000), "outdoor": (250, 500, 1000, 2000, 4000)}


def add_ball(
    frames: list[np.ndarray], camera: Camera, fps: float, rng: np.random.Generator, place: str | None = None
) -> tuple[list[np.ndarray], list[np.ndarray | None]]:
    """Copies the frames and flies one ball through them."""
    place = place or rng.choice(list(SHUTTERS))
    step = 1 / 960
    path = flight(rng, len(frames) / fps + step)
    exposure = min(1 / fps, 1 / rng.choice(SHUTTERS[place]))
    color = np.array([rng.uniform(60, 150), rng.uniform(190, 250), rng.uniform(170, 235)])  # BGR
    color = np.minimum(color * rng.uniform(0.5, 1.15), 255)
    result, spots = [], []
    for i, frame in enumerate(frames):
        begin = round(i / fps / step)
        frame = frame.copy()
        spots.append(draw_ball(frame, camera, path[begin : begin + max(1, round(exposure / step))], color))
        result.append(frame)
    return result, spots


FLOORS = {  # blue, green, clay, grass, gray and purple courts, as BGR
    "blue": (150, 95, 50),
    "green": (85, 120, 60),
    "clay": (70, 105, 185),
    "grass": (60, 135, 100),
    "gray": (120, 120, 120),
    "purple": (125, 60, 85),
}


def draw_court(
    camera: Camera, width: int, height: int, rng: np.random.Generator, place: str | None = None
) -> np.ndarray:
    """A plain drawn court. Only for practice runs and tests, when there is no real footage."""
    place = place or rng.choice(list(SHUTTERS))

    def spots(points: list[tuple[float, float, float]]) -> np.ndarray:
        return np.round(camera.project(np.array(points, float))[0] * 16).astype(np.int32)

    def fill(image: np.ndarray, points: list[tuple[float, float, float]], color) -> None:
        cv2.fillPoly(image, [spots(points)], tuple(map(float, color)), cv2.LINE_AA, 4)

    near, far, wide = camera.position[1] + 1.2, LENGTH + rng.uniform(3, 8), rng.uniform(8, 14)
    frame = _surroundings(camera, width, height, rng, place, far, wide)
    colors = [
        np.array(c) * rng.uniform(0.7, 1.2) + rng.uniform(-12, 12, 3) for c in rng.permutation(list(FLOORS.values()))
    ]
    court, around = colors[0], colors[0] if rng.random() < 0.4 else colors[1]
    fill(frame, [(-wide, near, 0), (wide, near, 0), (wide, far, 0), (-wide, far, 0)], around)
    start = max(near, 0) if near < 0 else near
    fill(
        frame,
        [(-HALF_WIDTH, start, 0), (HALF_WIDTH, start, 0), (HALF_WIDTH, LENGTH, 0), (-HALF_WIDTH, LENGTH, 0)],
        court,
    )
    singles, service = 4.115, 6.4
    lines = [
        ((-HALF_WIDTH, LENGTH), (HALF_WIDTH, LENGTH)),
        ((-singles, NET_Y - service), (singles, NET_Y - service)),
        ((-singles, NET_Y + service), (singles, NET_Y + service)),
        ((0, NET_Y - service), (0, NET_Y + service)),
        *(((x, start), (x, LENGTH)) for x in (-HALF_WIDTH, -singles, singles, HALF_WIDTH)),
    ]
    for (x1, y1), (x2, y2) in lines:
        if y1 < near:
            continue
        side = 0.03 if x1 == x2 else 0
        deep = 0.05 if y1 == y2 else 0
        corners = [(x1 - side, y1 - deep), (x2 - side, y2 - deep), (x2 + side, y2 + deep), (x1 + side, y1 + deep)]
        fill(frame, [(x, y, 0) for x, y in corners], (235, 235, 235))
    for _ in range(rng.integers(0, 5)):  # forgotten balls: they never move, so they must be ignored
        x, y = rng.uniform(-wide, wide), rng.uniform(max(near, 0) + 1, far)
        middle, depth = camera.project(np.array([x, y, 0.033]))
        size = max(1, round(camera.focal * 0.0335 / depth[0] * 16))
        cv2.circle(
            frame, tuple((middle[0] * 16).round().astype(int).tolist()), size, (90, 215, 200), -1, cv2.LINE_AA, 4
        )
    if place == "outdoor" and rng.random() < 0.6:
        frame = _shadows(frame, fill, rng, near, far, wide)

    net = frame.copy()
    ends = [(-NET_POST_X, NET_Y), (NET_POST_X, NET_Y)]
    mesh = [(*ends[0], 0), (*ends[1], 0), (*ends[1], NET_HEIGHT), (*ends[0], NET_HEIGHT)]
    fill(net, mesh, (30, 30, 30))
    dark = rng.uniform(0.3, 0.55)
    frame = cv2.addWeighted(net, dark, frame, 1 - dark, 0)
    cv2.polylines(frame, [spots(mesh[2:])], False, (240, 240, 240), max(1, width // 640), cv2.LINE_AA, 4)
    noise = rng.normal(0, rng.uniform(0.5, 4), (height // 2 + 1, width // 2 + 1, 3)).repeat(2, 0).repeat(2, 1)
    return np.clip(frame + noise[:height, :width], 0, 255).astype(np.uint8)


def _surroundings(
    camera: Camera, width: int, height: int, rng: np.random.Generator, place: str, far: float, wide: float
) -> np.ndarray:
    """Everything behind the court: a hall with bright lamps, or sky, trees and a fence."""
    ground = float(camera.project(np.array([0, far, 0]))[0][0, 1])
    top = float(camera.project(np.array([0, far, rng.uniform(2, 5)]))[0][0, 1])
    rows = np.arange(height, dtype=np.float32)[:, None, None]
    if place == "indoor":
        frame = np.broadcast_to(rng.uniform(35, 170, 3).astype(np.float32), (height, width, 3)).copy()
        frame[: max(0, int(top))] *= rng.uniform(0.6, 1.4)
        for _ in range(rng.integers(0, 14)):
            x, y = rng.uniform(0, width), rng.uniform(0, max(top, 1))
            size = (max(1, int(rng.uniform(2, 30))), max(1, int(rng.uniform(1, 8))))
            cv2.ellipse(frame, (int(x), int(y)), size, 0, 0, 360, (245, 250, 250), -1, cv2.LINE_AA)
    else:
        blue, pale = rng.uniform((170, 130, 80), (250, 200, 170)), rng.uniform(205, 250, 3)
        frame = pale + (blue - pale) * np.clip(1 - rows / max(ground, 1), 0, 1) * rng.uniform(0, 1)
        frame = np.broadcast_to(frame, (height, width, 3)).astype(np.float32).copy()
        trees = rng.uniform((15, 35, 20), (90, 120, 95))
        first, last = np.clip([top, ground + 1], 0, height).astype(int)
        frame[first:last] = trees + rng.normal(0, 14, (last - first, width, 1))
    return np.clip(frame, 0, 255).astype(np.uint8)


def _shadows(frame: np.ndarray, fill, rng: np.random.Generator, near: float, far: float, wide: float) -> np.ndarray:
    """Hard shadow edges from a fence, building or trees. The ball crosses them and changes against the floor."""
    dark = np.zeros(frame.shape[:2], np.uint8)
    if rng.random() < 0.5:
        edge, slant = rng.uniform(-wide, wide), rng.uniform(-4, 4)
        outside = wide if rng.random() < 0.5 else -wide
        fill(dark, [(edge, near, 0), (edge + slant, far, 0), (outside, far, 0), (outside, near, 0)], (255,))
    else:
        for _ in range(rng.integers(3, 12)):
            x, y, size = rng.uniform(-wide, wide), rng.uniform(near, far), rng.uniform(0.4, 3)
            around = np.linspace(0, 2 * np.pi, 9)[:-1]
            reach = size * rng.uniform(0.5, 1.2, 8)
            edge = zip(x + reach * np.cos(around), np.maximum(y + reach * np.sin(around), near), strict=True)
            fill(dark, [(float(a), float(b), 0.0) for a, b in edge], (255,))
    strength = rng.uniform(0.3, 0.7)
    return (frame * (1 - strength * dark[..., None] / 255.0)).astype(np.uint8)
