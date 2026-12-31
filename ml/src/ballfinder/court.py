"""Court and camera geometry.

Metres, seen from behind the near baseline: x is right, y is away from the camera, z is up. The origin is the middle of
the near baseline, on the ground.
"""

from dataclasses import dataclass, replace

import cv2
import numpy as np

HALF_WIDTH = 5.485  # to the doubles sideline
NET_Y = 11.885
LENGTH = 23.77
NET_POST_X = HALF_WIDTH + 0.914
NET_HEIGHT = 0.914
BALL_DIAMETER = 0.067

# The four points a person clicks once per session, in this order.
CLICK_NAMES = ("far left corner", "far right corner", "bottom of left net post", "bottom of right net post")
CLICK_POINTS = np.array(
    [[-HALF_WIDTH, LENGTH, 0], [HALF_WIDTH, LENGTH, 0], [-NET_POST_X, NET_Y, 0], [NET_POST_X, NET_Y, 0]], float
)


@dataclass(frozen=True)
class Camera:
    focal: float  # pixels
    center: tuple[float, float]  # middle of the picture, pixels
    rotation: np.ndarray  # world to camera
    position: np.ndarray  # metres

    @staticmethod
    def behind_baseline(
        width: int,
        height: int,
        up: float = 3.0,
        back: float = 6.4,
        side: float = 0.0,
        focal: float = 0.72,
        horizon: float = 0.28,
        pan: float = 0.0,
        roll: float = 0.0,
    ) -> "Camera":
        """`focal` is a share of the width, `horizon` how far down the picture it sits. Angles are in radians."""
        length = focal * width
        tilt = np.arctan2((0.5 - horizon) * height, length)
        forward = np.array([np.sin(pan) * np.cos(tilt), np.cos(pan) * np.cos(tilt), -np.sin(tilt)])
        right = np.array([np.cos(pan), -np.sin(pan), 0])
        down = np.cross(forward, right)
        right, down = np.cos(roll) * right + np.sin(roll) * down, np.cos(roll) * down - np.sin(roll) * right
        return Camera(length, (width / 2, height / 2), np.stack([right, down, forward]), np.array([side, -back, up]))

    @staticmethod
    def anywhere(rng: np.random.Generator, width: int, height: int) -> "Camera":
        """Any spot people really use: a small tripod, a fence, a balcony, off to one side, not quite level."""
        while True:
            back, side = rng.uniform(2.5, 10), float(np.clip(rng.normal(0, 1.2), -4, 4))
            camera = Camera.behind_baseline(
                width,
                height,
                up=float(np.exp(rng.uniform(np.log(1.0), np.log(6.5)))),
                back=back,
                side=side,
                focal=rng.uniform(0.6, 0.95),
                horizon=rng.uniform(0.12, 0.45),
                pan=float(np.arctan2(-side, back + NET_Y) + rng.normal(0, 0.03)),
                roll=rng.normal(0, 0.012),
            )
            spots, _ = camera.project(CLICK_POINTS)
            if (spots >= 0).all() and (spots < (width, height)).all():
                return camera

    @staticmethod
    def from_clicks(clicks: np.ndarray, width: int, height: int) -> tuple["Camera", float]:
        """Works out where the camera was. Also returns how far off the clicks are, in pixels."""
        clicks = np.asarray(clicks, float)
        best: tuple[float, Camera] | None = None
        for focal in width * np.geomspace(0.5, 2.0, 120):
            matrix = np.array([[focal, 0, width / 2], [0, focal, height / 2], [0, 0, 1]])
            found, turns, shifts, _ = cv2.solvePnPGeneric(CLICK_POINTS, clicks, matrix, None, flags=cv2.SOLVEPNP_IPPE)
            for turn, shift in zip(turns, shifts, strict=True) if found else ():
                rotation = cv2.Rodrigues(turn)[0]
                position = (-rotation.T @ shift).ravel()
                if position[2] <= 0 or position[1] >= NET_Y:
                    continue
                camera = Camera(focal, (width / 2, height / 2), rotation, position)
                error = float(np.abs(camera.project(CLICK_POINTS)[0] - clicks).max())
                if best is None or error < best[0]:
                    best = error, camera
        if best is None:
            raise ValueError("these four points do not look like a tennis court seen from behind a baseline")
        return best[1], best[0]

    def turned(self, before: np.ndarray, after: np.ndarray) -> "Camera":
        """This camera after it turned and zoomed without leaving its spot, from where things moved in the picture.

        Only direction and zoom are unknown, so a pixel of error stays a pixel, also far from the points used.
        """
        before, after = np.asarray(before, float), np.asarray(after, float)
        rays = np.column_stack([(before - self.center) / self.focal, np.ones(len(before))]) @ self.rotation

        def at(guess: np.ndarray) -> "Camera":
            turn = cv2.Rodrigues(guess[:3])[0] @ self.rotation
            return replace(self, rotation=turn, focal=self.focal * float(np.exp(guess[3])))

        def off(guess: np.ndarray) -> np.ndarray:
            return (at(guess).project(self.position + rays)[0] - after).ravel()

        guess = np.zeros(4)
        for _ in range(15):
            now = off(guess)
            slope = np.column_stack([(off(guess + step) - now) / 1e-5 for step in 1e-5 * np.eye(4)])
            weight = 1 / np.maximum(1, np.abs(now) / 2)  # points that disagree count less
            change = np.linalg.lstsq(slope * weight[:, None], -now * weight, rcond=None)[0]
            guess = guess + np.clip(change, -0.3, 0.3)
            if np.abs(change).max() < 1e-8:
                break
        return at(guess)

    def project(self, points: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Picture positions, and distance in front of the camera in metres."""
        local = (np.atleast_2d(points) - self.position) @ self.rotation.T
        depth = local[:, 2]
        return self.focal * local[:, :2] / depth[:, None] + self.center, depth

    def behind_net(self, points: np.ndarray) -> np.ndarray:
        """True where the net is between the camera and the point."""
        points = np.atleast_2d(points)
        share = (NET_Y - self.position[1]) / np.maximum(points[:, 1] - self.position[1], 1e-6)
        crossing = self.position + share[:, None] * (points - self.position)
        return (points[:, 1] > NET_Y) & (crossing[:, 2] < NET_HEIGHT) & (np.abs(crossing[:, 0]) < NET_POST_X)

    def far_court_above_net(self) -> float:
        """Share of the far half's floor that can be seen over the net, not through it."""
        depths = np.linspace(NET_Y + 0.01, LENGTH, 200)
        return float(1 - self.behind_net(np.stack([0 * depths, depths, 0 * depths], 1)).mean())

    def far_depth_per_pixel(self) -> float:
        """How many metres of court one pixel covers at the far baseline. Smaller is better for judging depth."""
        spots, _ = self.project(np.array([[0, LENGTH - 0.05, 0], [0, LENGTH + 0.05, 0]]))
        return float(0.1 / np.linalg.norm(spots[1] - spots[0]))


@dataclass(frozen=True)
class View:
    """A rectangle of the frame, resized to the fixed size the model expects."""

    name: str
    x: float
    y: float
    scale: float  # frame pixels per view pixel
    width: int
    height: int

    def to_view(self, point: np.ndarray) -> np.ndarray:
        return (np.asarray(point, float) - (self.x, self.y)) / self.scale

    def to_frame(self, point: np.ndarray) -> np.ndarray:
        return np.asarray(point, float) * self.scale + (self.x, self.y)

    def contains(self, point: np.ndarray) -> bool:
        x, y = self.to_view(point)
        return bool(0 <= x < self.width and 0 <= y < self.height)

    def cut(self, frame: np.ndarray) -> np.ndarray:
        # Pixel centres sit at half positions, hence the shift by half a pixel at both scales.
        shift = 0.5 * self.scale - 0.5
        back = np.array([[self.scale, 0, self.x + shift], [0, self.scale, self.y + shift]])
        if self.scale > 1:
            frame = cv2.GaussianBlur(frame, (0, 0), 0.45 * self.scale)
        flags = cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP
        return cv2.warpAffine(frame, back, (self.width, self.height), flags=flags, borderMode=cv2.BORDER_REPLICATE)


WHOLE_SIZE = (1024, 576)
FAR_SIZE = (1536, 448)


def views(camera: Camera, width: int, height: int) -> tuple[View, View]:
    """The far half in full detail, and the whole picture shrunk. The model looks at both."""
    side = HALF_WIDTH + 2.5
    corners, _ = camera.project(np.array([[-side, LENGTH, 0], [side, LENGTH, 0]]))
    # Both sides are checked, because the camera may be off-center or tilted.
    top = camera.project(np.array([[-HALF_WIDTH, LENGTH, 3.5], [HALF_WIDTH, LENGTH, 3.5]]))[0][:, 1].min()
    bottom = camera.project(np.array([[-HALF_WIDTH, NET_Y, 0], [HALF_WIDTH, NET_Y, 0]]))[0][:, 1].max()
    scale = max((corners[1, 0] - corners[0, 0]) / FAR_SIZE[0], (bottom - top) / FAR_SIZE[1])
    x = corners[:, 0].mean() - scale * FAR_SIZE[0] / 2
    far = View("far", float(x), float(bottom - scale * FAR_SIZE[1]), float(scale), *FAR_SIZE)

    scale = max(width / WHOLE_SIZE[0], height / WHOLE_SIZE[1])
    x, y = (width - scale * WHOLE_SIZE[0]) / 2, (height - scale * WHOLE_SIZE[1]) / 2
    return far, View("whole", x, y, scale, *WHOLE_SIZE)
