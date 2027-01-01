# Court Test

A small iPhone app that answers one question: can a phone record a whole match, find the ball and follow the players at the
same time, without getting too hot or falling behind? It is a test tool, not the real app.

## Try it on a Mac first

```sh
ios/scripts/add-model.sh          # puts the ball model into the app (default: ml/runs/miami-v2/best.pt)
ios/scripts/try-on-mac.sh         # opens a simulated iPhone (in Device Hub), with a saved match as the camera
ios/scripts/try-on-mac.sh --test  # clicks through every screen by itself
```

The simulator shows whether the **screens** work. It says nothing about speed: it has no Neural Engine or video chip, so it will
report "Has problems", and Apple's body tracking does not run in it. For the **analysis**, run the phone's code on the Mac:

```sh
cd ios/Kits
swift run -c release replay match.mp4 --marks x,y x,y x,y x,y --far far.mlpackage --whole whole.mlpackage --live --out /tmp/run
cd ../../ml && uv run python scripts/draw_run.py /tmp/run     # draws the ball and the players on the video
```

`--live` feeds pictures at their real speed and saves the video too, exactly as the phone does.

## Put it on the phone

1. Connect the iPhone with a cable and open `ios/CourtTest.xcodeproj`.
2. Choose **CourtTest** at the top left of the file list, then **Signing & Capabilities**, and pick your team. If the name is taken,
   change the bundle identifier, for example by adding your initials.
3. Choose your iPhone at the top and press Run. The first time, turn on **Settings > Privacy & Security > Developer Mode**, and
   trust yourself under **Settings > General > VPN & Device Management**.

With a free Apple account the app stops opening after 7 days. Press Run again to renew it. Do not delete the app first: that
deletes its recordings.

## The tests

| Test | Settings | Passes if |
|---|---|---|
| 10 minutes at home | Ball and players on | Everything on the result screen is green |
| 90 minutes, recording only | Both off | No pictures lost |
| 90 minutes, everything | Both on | No pictures lost, at least 98% searched, never "Hot" |

Unplug the phone, or the battery result means nothing. For the 10 minutes at home, point it at a picture of a court and mark that.

Each recording is a folder: connect the phone and open it in Finder > Files > Court Test > Runs. `draw_run.py` works on these too.

| File | Holds |
|---|---|
| `run.json` | Phone, settings, court marks |
| `part-1.mov`, ... | The video. A new part starts after a phone call. |
| `seconds.jsonl` | Every second: heat, battery, lost pictures, speed |
| `balls.jsonl` | Every possible ball in every picture |
| `bodies.jsonl` | The players' joints, 10 times a second and 30 around each hit |
| `hits.jsonl`, `parts.jsonl` | When a hit was heard; when each part of the video starts |

Times are seconds since the first picture. Positions are camera pixels (3840 x 2160), whatever size the video is saved in.

## Where to change what

| To change | Go to |
|---|---|
| What happens when the phone is hot; how often players are looked at | `RallyCore/.../Workload.swift` |
| When a test counts as passed | `RallyCore/.../RunLog.swift` (`RunSummary`) and `CourtTest/ResultView.swift` (`passed`) |
| How hits are heard | `RallyCore/.../HitListener.swift` |
| Court math, flight paths, reading the model's answer | `RallyCore/...`, **and** the same file in `ml/src/ballfinder` |
| How pictures are cut for the model | `Kits/Sources/AnalysisKit/PictureCutter.swift` |
| The order of work: what is skipped, what waits | `Kits/Sources/AnalysisKit/MatchEngine.swift` |
| Video size and quality | `Kits/Sources/CaptureKit/Recorder.swift` |
| Camera settings, shutter | `Kits/Sources/CaptureKit/Camera.swift` |
| What is written to the files | `Kits/Sources/MatchRun/Run.swift` |
| Screens | `CourtTest/` (one file per screen; `AppModel.swift` decides which one is shown) |

## How it works

```
camera, 60 a second --+--> Recorder ----------------------------> part-1.mov      (always first)
                      |
                      +--> PictureCutter --+--> BallModel, 3 at a time --> balls.jsonl
                                           +--> BodyFinder --------------> bodies.jsonl
microphone -----------+--> Recorder        ^
                      +--> HitListener ----+  "someone hit the ball: look closely"
```

- **Recording always wins.** The analysis never makes the camera wait. If it is behind, it skips pictures and counts them.
- **The video survives a crash.** The file is completed every 2 seconds.
- **Swings are seen from the start.** The sound of a hit comes after the swing began, so the last half second is always kept.
- **Same answers as Python.** `RallyCore` is compared with numbers from `ml/`. After changing `court.py`, `paths.py` or
  `finding.py`, run `uv run python scripts/swift_fixtures.py` in `ml/` and make both tests pass again.
