# RallyTally

iOS-only app (tennis first, then soccer): phones analyze matches on the device; the backend stores results, not raw matches.
Read `docs/architecture.md` before changing how parts connect.

## Backend

- Run `backend/scripts/test.sh` after any backend change. It takes seconds. Use `--clean` after changing a migration.
- Never edit a migration that has been deployed to a hosted project. Add a new one.
- Every new table needs row-level security, explicit grants, and a row in the matrix in
  `backend/supabase/tests/01_access_test.sql`. That test fails if a table or function is missed.
- Anything users must not call goes in the `private` schema, or is granted only to `service_role`.
- Database functions fail with `private.fail('short_code', http_status)`. List new codes in `docs/backend-api.md`.
- Edge Functions check the caller, then hand over to one database function, so each action is a single transaction.
- Deleting a `clips` row queues its video for deletion through a trigger. Never delete from R2 without going through the queue.
- Limits (uploads, sizes, lifetimes) live in `private.limits`, not in code.

## Ball model (`ml/`)

- Run `uv run pytest -q` and `uv run ruff check .` from `ml/` after any change. It takes about 30 seconds.
- Never split one session between training and testing, and never train on `test` sessions.
- The app is free and open source, but the model is published with it. Footage whose owner did not agree is added as
  `--rights private`. Do not weaken the check that keeps it out of the app.
- The model must work from about 1 to 6 m camera height, indoors and outdoors. Look at the scores per group, not only the total.
- Only labels marked `"by": "person"` are training data.
- PyTorch stays at the version coremltools supports. Use `samples.batches` for loading: tensors sent between processes hang on a Mac.

## iPhone code (`RallyCore/`, `ios/`)

- Run `swift test` in `RallyCore/` and in `ios/Kits/` after any change. For screens: `ios/scripts/try-on-mac.sh --test`.
- `RallyCore` holds rules and math only: no screens, camera or models. Kits never call each other; `MatchRun` connects them.
- `Court.swift`, `FlightPaths.swift` and `Heatmap.swift` must give the same answers as `ml/`. After changing either side, run
  `uv run python scripts/swift_fixtures.py` in `ml/`.
- Recording comes first. Nothing may make the camera wait, and lost pictures are always counted and shown.
- The simulator cannot judge speed or body tracking. Use `replay --live` on the Mac, then a real phone.

## Never commit

Video, datasets, model weights, or `.env` files.
