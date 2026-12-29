# Architecture

RallyTally does its heavy work on the phones. Recording, analysis and multi-angle replays need no internet.
The cloud keeps accounts, match history and shared clips.

**Built so far:** the backend. Everything marked "planned" below does not exist yet.

## Whole system

```mermaid
flowchart TB
  subgraph court["At the court (no internet needed), planned"]
    host["Host iPhone<br/>records, analyzes, merges events,<br/>plans highlights"]
    others["iPhones 2-4<br/>record, analyze, share clips"]
    host <-->|"room link: clock, events, score, clips"| others
  end
  subgraph cloud["Cloud"]
    supabase["Supabase<br/>login, database, functions"]
    r2["Cloudflare R2<br/>clips, model files"]
    page["Share page (planned)"]
  end
  viewer["Viewer's browser<br/>no account needed"]
  training["Model training on a Mac (planned)"]
  host -->|"stats, requests"| supabase
  others -->|"requests"| supabase
  host -->|"video, by signed link"| r2
  others -->|"video, by signed link"| r2
  supabase -->|"signs links, deletes files"| r2
  viewer --> page
  page -->|"looks up link"| supabase
  viewer -->|"video, by signed link"| r2
  training -->|"signed model"| r2
```

| If this fails | Then |
|---|---|
| No internet | Matches, stats and replays still work. Syncing waits. |
| Supabase is down | Sign-in, sync and new share links wait. The rest of the app works. |
| R2 is down | Uploads and shared videos wait. Files due for deletion stay queued. |
| The host phone dies | Other phones keep recording. Another can take over after the match. |

## Backend

```mermaid
flowchart LR
  app["iPhone app"] -->|"reads, sync_match,<br/>invites"| api["Data API"]
  app -->|"uploads, sharing,<br/>delete account"| fn["Edge Functions"]
  page["Share page server"] -->|"open-share"| fn
  api --> db[("Postgres<br/>row-level security")]
  fn --> db
  fn -->|"sign, check, delete"| r2[("R2")]
  cron["Nightly schedule"] -->|"nightly-cleanup"| fn
  db --- cron
  app -->|"video"| r2
```

| Table | Holds |
|---|---|
| `profiles` | Display name, playing hand, 18+ confirmation |
| `consents` | What each user agreed to and when. Add-only. |
| `blocks` | Who blocked whom |
| `matches` | Sport, format, times, score, host |
| `match_players` | Who played. Guests have a name but no account. |
| `match_invites` | Hashed invite codes that let someone claim a guest's spot |
| `match_stats` | One summary per player per match |
| `match_details` | Every point and shot, as one compressed file |
| `highlights` | The moment, title, and which phones to show in which order |
| `clips` | Uploaded video: a finished highlight (`share`) or one raw angle (`relay`) |
| `share_links` | Hashed public links to a clip |
| `corrections` | Stat fixes suggested by players |
| `reports` | Reports about shared clips |
| `private.limits` | Every limit and lifetime, in one row |
| `private.file_deletions` | Videos waiting to be deleted from R2 |

### Rules that shape the design

- **Video never passes through Supabase.** Phones and browsers use short-lived signed links straight to R2.
- **Everything is closed by default.** A table or function is reachable only if a migration grants it, and row-level
  security then limits which rows.
- **Only the host writes a match**, through `sync_match`. Other players read it and suggest corrections.
- **Nobody can be added by someone else.** The host names guests; a person links their own account with an invite.
- **Codes are stored as hashes.** A leaked database would not reveal working invites or share links.
- **Deleting is reliable.** Removing a clip row, for any reason, queues its video. Failed deletions are retried nightly.

### How a highlight is shared

```mermaid
sequenceDiagram
  participant P as iPhone
  participant F as Edge Functions
  participant D as Postgres
  participant R as R2
  P->>F: create-upload (type and size)
  F->>D: check membership and limits, reserve
  F-->>P: upload link, valid 10 minutes
  P->>R: upload video
  P->>F: finish-upload
  F->>R: check real type and size
  F->>D: mark ready for 90 days
  P->>F: create-share
  F-->>P: public link
```

## iPhone app (planned)

```mermaid
flowchart TB
  ui["Screens (SwiftUI)"] --> session["Match session<br/>owns the match state"]
  session --> capture["CaptureKit<br/>camera, audio, saving"]
  session --> analysis["AnalysisKit<br/>ball, players, court"]
  session --> room["RoomKit<br/>pairing, clock, clips"]
  session --> highlight["HighlightKit<br/>angles, slow motion, export"]
  session --> sync["CloudSync<br/>login, upload, retry"]
  capture & analysis & room & highlight & sync --> core["RallyCore: scoring, rallies, stats, replay plans<br/>MatchStore: local database and video files"]
```

- The five kits never call each other, so saved video can stand in for the camera in tests.
- Recording always comes first. Analysis runs separately and slows down if the phone gets hot.
- The room QR code carries a secret that encrypts the link between phones.
