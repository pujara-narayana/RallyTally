# Filming guide

How to film matches that teach the ball model something useful. The app has to work for everyone's tripod, court and
weather, so **variety matters more than hours**. Film one session, label it and check it before filming many more.

## What to cover

Aim for at least one training session in every box, on different courts:

| Camera height | Indoor | Outdoor |
|---|---|---|
| Under 2 m (normal tripod) | ☐ | ☐ |
| 2 to 3 m (tall tripod, fence mount) | ☐ | ☐ |
| Over 3 m (light stand, balcony) | ☐ | ☐ |

Outdoors, also vary the light: `cloudy`, `sunny`, and `shadows` (part of the court in sun, part in shade, which is the
hardest). `uv run ballfinder list` shows which boxes are still empty. You never need to measure the height: it is worked out
from four clicks on the labeling page.

Also vary court colors, new and old balls, clothes, singles and doubles, and neighboring courts in use. Always write down
the court with `--court`. Keep two courts that appear nowhere else for the final test (`--split test`), one indoor and one
outdoor.

## What height changes

Every height is welcome. It does change what the app can promise, because the net is in the way:

| Height | Far court floor seen over the net | One pixel at the far baseline, in 4K |
|---|---|---|
| 1.5 m | none, only through the net | about 22 cm of depth |
| 2.3 m | just the far baseline | about 15 cm |
| 3 m | about a third | about 11 cm |
| 4 m | about half | about 8 cm |

The ball itself can often still be seen through the net. What gets worse is judging **how deep** a far ball landed. The app
knows the height, so it can show those stats as less certain, or suggest raising the phone.

## Setup

1. Stand the phone **sideways** behind one baseline. Centered is best, but being a few meters to the side is fine.
2. Use the main (1x) camera. The far court must be in the picture, with **both net posts**. Near corners may be cut off.
3. Do not move or zoom while filming.
4. Plug in a power bank and turn on Airplane Mode, so a call cannot stop the recording. In summer, keep the phone in shade.
5. Weigh down tall stands, and keep them away from the players.

## Camera settings

Use Apple's Camera app: **4K at 60 frames a second, HDR Video off, High Efficiency format**. Touch and hold on the court to lock
focus and exposure.

After the first session in a new place, step through a few fast shots on the labeling page. If the ball is a long streak instead
of a dot, the shutter is too slow for that light. The free
[Blackmagic Camera](https://apps.apple.com/app/id6449580241) app lets you set it: 1/500 is a good start. Keep the streaky session
too, because other people's phones will produce the same.

## What to film

- 30-40 minutes per session: rallies, serves, and points played normally. Expect roughly 400 MB a minute, so 12-16 GB.
- Leave the time between points in. The model must also learn what "no ball in play" looks like.

## Copying to the Mac

Use a cable or AirDrop and keep the original file: messaging apps and some cloud services shrink video. Then follow
[ml/README.md](../ml/README.md). Keep a second copy on an external drive, because videos never go into git.

## Using other people's videos

The app is free and open source, which makes more videos usable. It does not replace the owner's permission: publishing the
app also publishes the model that learned from them. `ballfinder add` asks which group a video belongs to:

| `--rights` | When | Result |
|---|---|---|
| `licensed` | The owner allows any reuse: CC BY, public domain, or written permission | No limits |
| `noncommercial` | The owner allows reuse that makes no money, such as CC BY-NC | Can go in the app, but the model file must be shared as "non-commercial use only", separately from the Apache-2.0 code |
| `private` | Everything else, including ordinary YouTube videos and broadcasts | Your own experiments only. Not exported for the app |

For the first two, put the link and license in `--note`.

YouTube's terms do not allow downloading unless YouTube or the owner permits it, even for CC BY videos. It is best to ask the
owner for the original file. Many players say yes to a free, open-source tennis app, and the original is sharper too.
Videos at 1080p or 30 frames a second are usable, but teach less about the far side.
