"""Commands. Run `uv run ballfinder --help`."""

import argparse
import json
from pathlib import Path

from . import sessions


def main() -> None:
    parser = argparse.ArgumentParser(prog="ballfinder", description="Film, label, train and check the ball model.")
    commands = parser.add_subparsers(dest="command", required=True)

    p = commands.add_parser("demo", help="make a pretend match to practise labeling on")
    p.add_argument("--height", type=float, default=3.0, help="camera height in metres")
    p.add_argument("--place", default="indoor", choices=sessions.PLACES)

    commands.add_parser("list", help="show all footage and how much is labeled")
    commands.add_parser("label", help="open the labeling page")

    p = commands.add_parser("add", help="bring in a video and cut clips to label")
    p.add_argument("video", type=Path)
    p.add_argument("--name", required=True, help="for example 2027-01-10-club-a")
    p.add_argument("--court", required=True, help="which court it was filmed on")
    p.add_argument("--place", required=True, choices=sessions.PLACES)
    p.add_argument("--light", choices=sessions.LIGHTS, help="needed outdoors; indoors it is lamps unless you say so")
    p.add_argument("--rights", required=True, choices=[r for r in sessions.RIGHTS if r != "practice"])
    p.add_argument("--split", default="train", choices=sessions.SPLITS, help="test sessions are never trained on")
    p.add_argument("--note", default="", help="link and license, for footage that is not yours")
    p.add_argument("--clips", type=int, default=20)

    p = commands.add_parser("more", help="cut more clips from a session")
    p.add_argument("session")
    p.add_argument("--clips", type=int, default=20)
    p.add_argument("--at", type=float, nargs="+", help="start at these seconds of the video instead of around hits")

    p = commands.add_parser("check", help="pilot result: how often can the ball be seen?")
    p.add_argument("session")

    p = commands.add_parser("train", help="train a model")
    p.add_argument("name", help="a new name for this run")
    p.add_argument("--practice", action="store_true", help="use made-up balls only")
    p.add_argument("--from", dest="start_from", type=Path, help="continue from an earlier model")
    p.add_argument("--rounds", type=int, default=20)
    p.add_argument("--steps", type=int, default=300)
    p.add_argument("--batch", type=int, default=8)
    p.add_argument("--rate", type=float, default=1e-3)
    p.add_argument("--made-up", type=float, default=0.3, help="share of made-up balls next to real ones")
    p.add_argument("--stem-stride", type=int, default=2, choices=(1, 2), help="1 is the original, slower WASB")
    p.add_argument("--use-private", action="store_true", help="also learn from footage whose owner did not agree")

    p = commands.add_parser("guess", help="let a model label first, so you only correct it")
    p.add_argument("session")
    p.add_argument("--model", type=Path, required=True)

    p = commands.add_parser("score", help="score a model on one group of sessions")
    p.add_argument("--model", type=Path, required=True)
    p.add_argument("--split", default="val", choices=sessions.SPLITS)

    p = commands.add_parser("export", help="make the Core ML files for the iPhone")
    p.add_argument("--model", type=Path, required=True)
    p.add_argument("--experiment", action="store_true")

    options = vars(parser.parse_args())
    globals()[f"_{options.pop('command')}"](**options)


def _demo(height: float, place: str) -> None:
    from . import demo

    names = {s.name for s in sessions.all_sessions()}
    name = next(n for n in (f"practice-{i}" for i in range(1, 1000)) if n not in names)
    print("Drawing a pretend match...")
    demo.make(name, seed=len(names), height=height, place=place)
    print(f"Made {name}. Now run: uv run ballfinder label\nAfterwards: uv run ballfinder check {name}")


def _list() -> None:
    found = sessions.all_sessions()
    for session in found:
        clips = session.clips()
        done, total = sum(len(c.checked()) for c in clips), sum(len(c) for c in clips)
        info, camera = session.info, session.camera()
        height = f"{camera.position[2]:.1f} m" if camera else "?"
        light = info.get("light", "?")
        print(
            f"{session.name:28} {info['rights']:13} {info['split']:6} {session.place or '?':8} {light:8}"
            f" {height:>6}  {done}/{total} labeled  court: {info['court']}"
        )
    if missing := sessions.gaps([s for s in found if s.info["rights"] != "practice"]):
        print(f"\nNo training footage yet for: {'; '.join(missing)}")


def _label() -> None:
    from . import labeling

    labeling.serve()


def _add(clips: int, **details) -> None:
    session = sessions.add(**details)
    for problem in sessions.problems(session.info["video"]):
        print(f"Warning: {problem}")
    if session.moving:
        print("The camera moves, so each clip is held still. Moments that do not fit together are skipped.")
    _more(session.name, clips)


def _more(session: str, clips: int, at: list[float] | None = None) -> None:
    made = sessions.pick_clips(sessions.open_session(session), len(at) if at else clips, frames=30, at=at)
    print(f"Cut {made} clips ({made * 30} frames) from {session}. Now run: uv run ballfinder label")


def _check(session: str) -> None:
    from . import demo
    from .finding import visibility

    found = sessions.open_session(session)
    if found.info["rights"] == "practice":
        print(demo.grade(found))
        return
    counts = visibility(found)
    camera = found.camera()
    over, depth = camera.far_court_above_net(), camera.far_depth_per_pixel() * 100
    print(f"Camera: {camera.position[2]:.1f} m high. {over:.0%} of the far court is seen over the net.")
    print(f"At the far baseline, one pixel is about {depth:.0f} cm of depth.")
    for side, (seen, unseen) in counts.items():
        if seen + unseen:
            print(f"{side:4} view: ball visible in {seen / (seen + unseen):.0%} of {seen + unseen} frames in play")
    seen, unseen = counts["far"]
    if seen + unseen < 200:
        print("That is too few far-side frames to decide. Label at least 200.")
    elif seen / (seen + unseen) >= 0.85:
        print("GOOD: far-side stats should work from this height and light.")
    else:
        print("BELOW 85%: far-side stats will be unreliable from this height and light. Still useful to learn from.")


def _train(**settings) -> None:
    from .training import train

    print(f"Best model: {train(**settings)}")


def _guess(session: str, model: Path) -> None:
    from .finding import follow
    from .training import load

    found = sessions.open_session(session)
    if found.camera() is None:
        raise SystemExit("Mark the court first: uv run ballfinder label")
    network, _ = load(model)
    count = 0
    for clip in found.clips():
        labels = clip.checked()
        for index, guess in enumerate(follow(network, clip, clip.views())):
            if index not in labels:
                where = (
                    {"state": "ball", "x": round(guess["x"], 2), "y": round(guess["y"], 2)}
                    if guess
                    else {"state": "none"}
                )
                labels[index] = where | {"by": "model"}
                count += 1
        clip.save_labels(labels)
    print(f"Guessed {count} frames. In the labeling page, press Enter to keep a guess or click to correct it.")


def _score(model: Path, split: str) -> None:
    from .finding import score
    from .training import load

    network, about = load(model)
    chosen = [s for s in sessions.all_sessions() if s.info["split"] == split and s.info["rights"] != "practice"]
    if used := {s.name for s in chosen} & set(about["sessions"]):
        print(f"Warning: the model was trained on {', '.join(sorted(used))}, so this score is too good.")
    for name, result in score(network, chosen).items():
        line = result.summary()
        sides = [
            f"{side} found {line[side]['found']:.0%} of {line[side]['balls']}"
            if line[side]["balls"]
            else f"{side} none"
            for side in ("far", "near")
        ]
        print(f"{name:10} F1 {line['f1']:.3f}   {'   '.join(sides)}   false alarms {line['false_alarms']:.1%}")


def _export(model: Path, experiment: bool) -> None:
    from .exporting import export

    print(json.dumps(export(model, experiment), indent=1))


if __name__ == "__main__":
    main()
