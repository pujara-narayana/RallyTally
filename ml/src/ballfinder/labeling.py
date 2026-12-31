"""The labeling page. Runs only on this computer; nothing is uploaded."""

import json
import re
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files

import numpy as np

from .court import CLICK_NAMES, Camera, View, views
from .sessions import STATES, Clip, Session, all_sessions

PORT = 8765
# Saving reads the file, changes one label and writes it back. Holding a key sends many saves at once.
SAVING = threading.Lock()


def _box(view: View) -> list[float]:
    return [view.x, view.y, view.scale * view.width, view.scale * view.height]


def describe(session: Session) -> dict:
    def about(clip: Clip) -> dict:
        found = clip.views()
        return {
            "name": clip.name,
            "frames": len(clip),
            "labels": clip.labels(),
            "far": _box(found[0]) if found else None,
        }

    return {
        "name": session.name,
        "size": session.size,
        "clicks": session.info["clicks"],
        "clips": [about(c) for c in session.clips()],
    }


def save_clicks(clip: Clip, clicks: list) -> dict:
    """The court is marked on one clip, and counts for the whole session."""
    session = clip.session
    points = np.array(clicks, float)
    if points.shape != (4, 2) or not np.isfinite(points).all():
        raise ValueError("four points are needed")
    # Four clicks on nearly the same spot fit a court seen from very far away, so rule that out first.
    if np.ptp(points[:, 0]) < 0.15 * session.size[0]:
        raise ValueError("these points are too close together. Click the court, not the ball")
    camera, error = Camera.from_clicks(points, *session.size)
    if error > 0.01 * session.size[0]:
        raise ValueError("these points do not fit a tennis court. Check the order and try again")
    views(camera, *session.size)
    session.info |= {"clicks": points.round(2).tolist(), "marked_on": clip.name}
    session.save()
    return {
        "height": round(float(camera.position[2]), 1),
        "back": round(float(-camera.position[1]), 1),
        "far_depth_cm": round(camera.far_depth_per_pixel() * 100),
    }


def save_label(clip: Clip, index: int, label: dict | None) -> None:
    if not 0 <= index < len(clip):
        raise ValueError("no such frame")
    labels = clip.labels()
    if label is None:
        labels.pop(index, None)
    else:
        if label["state"] not in STATES:
            raise ValueError("unknown state")
        labels[index] = {"state": label["state"], "by": "person"}
        if label["state"] == "ball":
            x, y = float(label["x"]), float(label["y"])
            width, height = clip.session.size
            if not (0 <= x < width and 0 <= y < height):
                raise ValueError("outside the picture")
            labels[index] |= {"x": round(x, 2), "y": round(y, 2)}
    clip.save_labels(labels)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if not self._local():
            return
        if self.path == "/":
            self._send(200, "text/html; charset=utf-8", files("ballfinder").joinpath("labeling.html").read_bytes())
        elif self.path == "/api/sessions":
            self._json(200, {"points": CLICK_NAMES, "sessions": [describe(s) for s in all_sessions() if s.clips()]})
        elif match := re.fullmatch(r"/frame/([a-z0-9-]+)/(\d+)/(\d{3})\.jpg", self.path):
            clip = self._clip(match[1], match[2])
            path = clip.folder / f"{match[3]}.jpg" if clip else None
            if path and path.exists():
                self._send(200, "image/jpeg", path.read_bytes(), "max-age=86400")
            else:
                self._json(404, {"error": "not found"})
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self) -> None:
        # Another website open in the same browser cannot send this content type without permission.
        if not self._local() or self.headers.get("content-type") != "application/json":
            return self._json(400, {"error": "bad request"})
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))))
            session = next(s for s in all_sessions() if s.name == body["session"])
            clip = self._clip(session.name, body["clip"])
            if clip is None:
                raise ValueError("no such clip")
            if self.path == "/api/clicks":
                with SAVING:
                    return self._json(200, save_clicks(clip, body["clicks"]) | {"session": describe(session)})
            if self.path == "/api/label":
                with SAVING:
                    save_label(clip, int(body["frame"]), body["label"])
                return self._json(200, {})
        except (ValueError, KeyError, TypeError, StopIteration) as error:
            return self._json(400, {"error": str(error) or "bad request"})
        self._json(404, {"error": "not found"})

    def _clip(self, session: str, clip: str) -> Clip | None:
        return next((c for s in all_sessions() if s.name == session for c in s.clips() if c.name == clip), None)

    def _local(self) -> bool:
        if self.headers.get("host", "").split(":")[0] in ("127.0.0.1", "localhost"):
            return True
        self._json(403, {"error": "local only"})
        return False

    def _json(self, status: int, value: dict) -> None:
        self._send(status, "application/json", json.dumps(value).encode())

    def _send(self, status: int, kind: str, body: bytes, cache: str = "no-store") -> None:
        self.send_response(status)
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(body)))
        self.send_header("cache-control", cache)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_) -> None:
        pass


def serve(port: int = PORT, show: bool = True) -> None:
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Labeling at http://127.0.0.1:{port}  (Control-C to stop)")
    if show:
        webbrowser.open(f"http://127.0.0.1:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()
