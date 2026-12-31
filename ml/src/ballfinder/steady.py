"""For footage from a hand-held camera: holds each clip still, and finds the same court again in every clip.

A camera that turns and zooms from one spot changes the picture in a simple way (a homography), and everything that
stands still, such as lines, fences and seats, shows what that change was.
"""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import cv2
import numpy as np

DETAIL = 1920  # pictures are compared at this width; more takes longer and gains nothing
ENOUGH = 40  # matching points needed to trust a result; chance alone gives about 10


@dataclass(frozen=True)
class Landmarks:
    points: np.ndarray  # frame pixels
    looks: np.ndarray


def overlay(frames: list[np.ndarray]) -> np.ndarray:
    """Where a logo or score sits on top of the video: 0 there, 255 elsewhere.

    It never moves on the screen, so it would "prove" that the camera did not move either.
    Its edges are in the same place in every picture, while those of the scene come and go.
    """
    slopes = []
    for frame in frames:
        gray = cv2.GaussianBlur(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (0, 0), 1).astype(np.float32)
        slopes.append(np.stack([cv2.Sobel(gray, -1, 1, 0), cv2.Sobel(gray, -1, 0, 1)]).astype(np.float16))
    slopes = np.array(slopes, np.float32)
    usual = np.median(slopes, axis=0)
    strength = np.linalg.norm(usual, axis=0)
    same = np.linalg.norm(slopes - usual, axis=1) < 0.5 * strength + 5
    steady = (strength > 25) & (same.mean(0) > 0.85)
    # Letters are many edges close together. A lone edge is more likely chance.
    crowded = cv2.boxFilter(steady.astype(np.float32), -1, (41, 41)) > 0.1
    return np.where(cv2.dilate(crowded.astype(np.uint8), np.ones((41, 41))) > 0, 0, 255).astype(np.uint8)


def landmarks(frame: np.ndarray, use: np.ndarray | None = None, count: int = 3000) -> Landmarks:
    """`use` is 255 where the picture may be used, from `overlay`."""
    shrink = min(1.0, DETAIL / frame.shape[1])
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    if shrink < 1:
        gray = cv2.resize(gray, None, fx=shrink, fy=shrink, interpolation=cv2.INTER_AREA)
    if use is not None:
        use = cv2.resize(use, gray.shape[::-1], interpolation=cv2.INTER_NEAREST)
    points, looks = cv2.SIFT_create(count).detectAndCompute(gray, use)
    spots = np.array([p.pt for p in points], np.float32).reshape(-1, 2) / shrink
    return Landmarks(spots, looks if looks is not None else np.zeros((0, 128), np.float32))


@dataclass(frozen=True)
class Change:
    """How to get from one picture to another."""

    matrix: np.ndarray  # 3x3, takes a spot in the first picture to the same spot in the second
    before: np.ndarray  # the points this is based on, in the first picture
    after: np.ndarray  # and in the second


def change(a: Landmarks, b: Landmarks) -> Change | None:
    if min(len(a.points), len(b.points)) < ENOUGH:
        return None
    pairs = [m for m, other in cv2.BFMatcher().knnMatch(a.looks, b.looks, k=2) if m.distance < 0.7 * other.distance]
    if len(pairs) < ENOUGH:
        return None
    here, there = a.points[[m.queryIdx for m in pairs]], b.points[[m.trainIdx for m in pairs]]
    cv2.setRNGSeed(0)  # the same video always gives the same clips
    matrix, agree = cv2.findHomography(here, there, cv2.RANSAC, 3.0)
    if matrix is None or agree.sum() < ENOUGH:
        return None
    keep = agree.ravel() > 0
    return Change(matrix, here[keep], there[keep])


def move(points: np.ndarray, matrix: np.ndarray) -> np.ndarray:
    return cv2.perspectiveTransform(np.asarray(points, float).reshape(-1, 1, 2), matrix).reshape(-1, 2)


def largest_shift(matrix: np.ndarray, width: int, height: int) -> float:
    """How far a corner of the picture moves, in pixels."""
    corners = np.array([[0, 0], [width, 0], [0, height], [width, height]], float)
    return float(np.linalg.norm(move(corners, matrix) - corners, axis=1).max())


def overlap(matrix: np.ndarray, width: int, height: int) -> float:
    """Share of the picture that is also in the other one."""
    corners = np.array([[0, 0], [width, 0], [width, height], [0, height]], np.float32)
    area, _ = cv2.intersectConvexConvex(move(corners, np.linalg.inv(matrix)).astype(np.float32), corners)
    return area / (width * height)


def best_reference(frames: list[np.ndarray], use: np.ndarray | None = None) -> tuple[int, bool]:
    """Which picture looks most like all the others, and whether the camera moved between them."""
    height, width = frames[0].shape[:2]
    with ThreadPoolExecutor() as pool:
        marks = list(pool.map(lambda f: landmarks(f, use), frames))
    pairs = [(i, j) for i in range(len(frames)) for j in range(i)]
    with ThreadPoolExecutor() as pool:
        found = list(pool.map(lambda p: change(marks[p[0]], marks[p[1]]), pairs))
    agree = np.zeros((len(frames), len(frames)))
    shifts = []
    for (i, j), one in zip(pairs, found, strict=True):
        if one is not None:
            agree[i, j] = agree[j, i] = len(one.before)
            shifts.append(largest_shift(one.matrix, width, height))
    return int(np.median(agree, axis=1).argmax()), bool(shifts) and float(np.median(shifts)) > 0.01 * width


def hold_still(frames: list[np.ndarray], use: np.ndarray | None = None) -> tuple[list[np.ndarray], float] | None:
    """Every picture as if the camera had stayed where it was in the middle one. Also returns how far it moved.

    None when the pictures do not fit together, for example because the video cuts to another scene.
    """
    height, width = frames[0].shape[:2]
    with ThreadPoolExecutor() as pool:
        marks = list(pool.map(lambda f: landmarks(f, use), frames))
        middle = marks[len(frames) // 2]
        changes = list(pool.map(lambda m: change(m, middle), marks))
    if any(one is None for one in changes):
        return None
    found = [one.matrix for one in changes]
    # Even a fast pan moves less than this from one picture to the next. A jump means the video was cut here.
    for one, following in zip(found, found[1:], strict=False):
        if largest_shift(np.linalg.inv(following) @ one, width, height) > 0.025 * width:
            return None
    result = [
        frame
        if i == len(frames) // 2
        else cv2.warpPerspective(frame, matrix, (width, height), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
        for i, (frame, matrix) in enumerate(zip(frames, found, strict=True))
    ]
    return result, max(largest_shift(matrix, width, height) for matrix in found)
