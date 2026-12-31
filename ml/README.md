# Ball model

Teaches a small model to find a tennis ball in phone video. The result runs on the iPhone; nothing here runs in the cloud.

**Status:** trained on one real match with confirmed labels (1080p, hand-held, outdoors at night), on top of made-up balls. It
clearly helped on a second match from another court (720p, 30 frames a second, indoors), but that is one training match: fast
balls near the camera are still often missed, and it points at balls from other courts. Both matches are `private`, so this
model is for experiments and not for the app.

## Set up

```sh
brew install uv ffmpeg
cd ml && uv sync
```

Run everything below from the `ml` folder.

## 1. Practise labeling (10 minutes, no footage needed)

```sh
uv run ballfinder demo                # draws a pretend match; try --height 1.5 --place outdoor
uv run ballfinder label               # opens the labeling page
uv run ballfinder check practice-1    # compares your clicks with the right answers
```

On the page, first click four court points. Then, for each frame:

- **Click the middle of the ball.** If it is a streak, click the middle of the streak. The next frame opens by itself.
- **Space:** a ball is in play, but you cannot see it (behind a player, or lost in the net).
- **N:** no moving match ball. Balls lying around or on other courts do not count. The match ball does count while it moves, also
  after the point or when it is bounced before a serve: in three frames the model cannot tell the difference.
- **Enter:** keep a guess the model made. Hold it to run through a clip, and stop where the ring leaves the ball.

Press **F** to zoom to the far court, and hold **←** **→** to see the ball move. Movement is the best way to find a far ball.
Everything is saved as you go.

## 2. Pilot: one real session

Film it with the [filming guide](../docs/filming-guide.md), then:

```sh
uv run ballfinder add ~/Movies/match.mov --name 2027-01-10-club-a --court "Club A, court 2" --place indoor --rights own
uv run ballfinder label
uv run ballfinder check 2027-01-10-club-a
uv run ballfinder list                # all footage, and which heights and places are still missing
```

Outdoors, use `--place outdoor --light sunny` (or `cloudy`, `shadows`, `lamps`). The camera height is worked out from your court clicks.

A tripod is best, but a hand-held video that turns and zooms works too: each clip is held still, the court is still marked only
once, and jump cuts and scenes without the court are skipped. This needs a camera that stays in one spot.

Clips are picked by the sound of hits. With other courts close by, many will show no play; then choose moments yourself, in
seconds: `uv run ballfinder more 2027-01-10-club-a --at 28 84.5 101`.

`add` cuts 20 half-second clips (600 frames) around racket hits. `check` says how often you could see the ball on the far side.
At 85% or more, far-side stats should work from that height and light. Below that the session is still worth training on, but
the app should not promise far-side stats there.

## 3. Train

Give two sessions `--split val` (to compare models) and two `--split test` (for the final score only) when you add them.

```sh
uv run ballfinder train practice --practice                             # made-up balls only
uv run ballfinder train real-v1 --from runs/practice/best.pt            # then real ones
uv run ballfinder score --model runs/real-v1/best.pt                    # on the val sessions
uv run ballfinder guess 2027-01-24-club-c --model runs/real-v1/best.pt  # it labels first, you correct
```

`guess` replaces earlier guesses, but never what a person confirmed. It links finds into flight paths; `score` judges every frame
on its own, so it is stricter.

`score` also lists each camera height, place and light on its own, so a weak spot cannot hide behind a good average.
Each run takes roughly half an hour to an hour on an M6 Mac. Only labels confirmed by a person are used for training.

## 4. iPhone files

```sh
uv run ballfinder export --model runs/real-v1/best.pt
```

This makes two Core ML files and checks that they give the same answers. To measure speed on your phone: connect it, open a
file in Xcode, choose **Performance**, then **+**, and pick the phone. Both files together must stay well under **50 ms**.

## How it works

- **Model** ([model.py](src/ballfinder/model.py)): the [WASB](https://github.com/nttcom/WASB-SBDT) design (MIT), 1.5 million
  parameters. It sees three frames at once, because movement separates a ball from a white line. The first layer runs at half
  detail, which is about 4 times faster. `--stem-stride 1` trains the original for comparison.
- **Two views** ([court.py](src/ballfinder/court.py)): the far half of the court in full 4K detail, and the whole picture
  shrunk. The four court clicks give the camera position, and from that the far view.
- **Made-up balls** ([synthetic.py](src/ballfinder/synthetic.py)): balls with real flight paths and motion blur, added to drawn
  courts and to your own footage after its own ball has been averaged away. Drawn cameras stand 1 to 6.5 m high, also off to one
  side or not quite level, indoors under lamps or outdoors with sky, trees and shadows.
- **Moving cameras** ([steady.py](src/ballfinder/steady.py)): things that stand still, such as seats and lines, show how the camera
  turned. Logos on top of the video are found and ignored, because they never move.
- **Flight paths** ([paths.py](src/ballfinder/paths.py)): a ball moves smoothly, a spectator does not. The app will need this too.
- **Honest scores** ([finding.py](src/ballfinder/finding.py)): sessions are kept whole, so the model is never tested on a match it
  trained on. A find counts within 8 view pixels, about one and a half ball widths at the far baseline.
- **Rights:** a model follows the strictest footage it ever learned from. `noncommercial` is written into the exported files.
  After `private` footage, `export` refuses to make app files.

## Tests

```sh
uv run pytest -q && uv run ruff check . && uv run ruff format --check .
```
