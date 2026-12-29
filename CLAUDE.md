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

## Never commit

Video, datasets, model weights, or `.env` files.
