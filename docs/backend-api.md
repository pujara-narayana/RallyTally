# Backend API

For the iPhone app and the share page. Examples use the local address `http://127.0.0.1:54321`.

There are three kinds of call:

| Kind | Address | Used for |
|---|---|---|
| Data | `GET /rest/v1/<table>` | Reading, and a few simple writes |
| Database function | `POST /rest/v1/rpc/<name>` | Matches and invites |
| Edge Function | `POST /functions/v1/<name>` | Anything that touches video |

Send these headers with every call from the app:

```
apikey: <the project's public key>
Authorization: Bearer <the user's login token>
Content-Type: application/json
```

Sign-in uses Supabase Auth; the Supabase Swift library handles it and refreshes the token.

## Errors

| From | Shape |
|---|---|
| Edge Function | `{"error": "clip_not_found"}` |
| Data or database function | `{"message": "not_host", "code": "PT403", ...}` |

The HTTP status always matches. Show your own text for each code; never show the code itself.
Codes the app should handle: retry later on `5xx`, refresh the login on `401`.

## Account

**New users must confirm they are 18+ before saving or joining a match.**

| Call | Body | Notes |
|---|---|---|
| `rpc/confirm_adult` | `{"p_version": "2027-01"}` | `p_version` is the version of the text the user agreed to |
| `rpc/my_account` | `{}` | Your profile, whether 18+ is confirmed, and shares used in the last 30 days |
| `PATCH profiles?id=eq.<you>` | `{"display_name": "Alex", "playing_hand": "left"}` | Name: 1-40 characters, no spaces at the ends |
| `POST consents` | `{"kind": "filming", "version": "1", "granted": true}` | `terms`, `filming` or `training_video`. A change of mind is a new row. |
| `POST blocks` | `{"blocked_id": "<user>"}` | Hides profiles both ways and stops invites between the two |
| `DELETE blocks?blocked_id=eq.<user>` | | |
| `delete-account` | `{"confirm": "DELETE"}` | Permanent. Details below. |

**Deleting an account** removes the profile, consents and all uploaded videos. Matches that nobody else joined are deleted.
Matches with other players stay, showing "Deleted player". If it fails partway, calling it again is safe.

## Matches

### `rpc/sync_match`

Saves a whole match. The host's phone creates every id and raises `revision` each time something changes.

```json
{"p_match": {
  "id": "<uuid>", "revision": 3,
  "sport": "tennis", "format": "singles",
  "started_at": "2027-05-01T15:00:00Z", "ended_at": "2027-05-01T16:20:00Z",
  "venue_name": "Court 4", "surface_length_m": null, "surface_width_m": null,
  "score": {"sets": [[6, 4], [7, 5]]},
  "players": [
    {"id": "<uuid>", "name": "Alex", "side": 1, "is_me": true},
    {"id": "<uuid>", "name": "Sam", "side": 2}],
  "stats": [{"player_id": "<uuid>", "stats": {"shots": 312}}],
  "highlights": [{"id": "<uuid>", "player_id": "<uuid>", "kind": "winner", "title": "Backhand winner",
                  "at_ms": 61000, "angles": [{"phone": 1}, {"phone": 2}]}],
  "details": {"format_version": 1, "gzip_base64": "<compressed points and shots>"}
}}
```

| Reply `status` | Meaning |
|---|---|
| `saved` | Stored |
| `unchanged` | This revision was already stored. Safe to ignore. |
| `stale` | A newer revision is stored. Its number is in `revision`. |

- Always send the complete match. Players, stats and highlights you leave out are removed. Leaving out `details` keeps the old ones.
- Mark at most one player `is_me`, or none if the host is only filming. Other people join with an invite.
- A joined player's name is theirs; the name you send for them is ignored.
- `format`: `singles` or `doubles` for tennis, `1v1` to `8v8` for soccer (uneven sides are allowed).
- `kind`: `rally`, `serve`, `winner`, `goal`, `save`, `tapped` or `other`.
- `details` and highlight titles should not contain surnames. In `details`, refer to players by id.
- Limits: 4 players for tennis and 24 for soccer, 200 highlights, 4 angles, 2 MB of compressed details, 50 new matches a day.

Errors: `age_not_confirmed` `not_host` `invalid_match` `wrong_player_count` `more_than_one_me` `spot_taken` `too_many_highlights`
`match_too_large` `too_many_matches`

### Invites

| Call | Body | Reply | Errors |
|---|---|---|---|
| `rpc/create_invite` | `{"p_match": "<uuid>", "p_player": "<uuid>"}` | `{"token": "...", "expires_at": "..."}` | `not_host` `player_not_found` `spot_taken` |
| `rpc/join_match` | `{"p_token": "..."}` | `{"match_id": "...", "player_id": "..."}` | `invite_not_valid` `already_in_match` `spot_taken` |

An invite works once, for 7 days. A new invite for the same spot replaces the old one. The token cannot be read again later.

### Reading

Only people in the match can read it.

```
GET matches?select=*,match_players(*)&order=started_at.desc
GET match_stats?match_id=eq.<uuid>
GET highlights?match_id=eq.<uuid>
GET clips?select=id,highlight_id,owner_id,purpose,status,expires_at&match_id=eq.<uuid>
```

- `profiles`, `clips` and `share_links` have hidden columns, so you must list the columns you want. `select=*` is refused.
- `match_details.payload_gzip` arrives as text starting with `\x`, followed by hexadecimal.
- The host can `DELETE matches?id=eq.<uuid>`. This removes it for everyone, including its videos.

### Corrections

Any player can `POST corrections` with
`{"match_id": "...", "player_id": "...", "field": "forehand", "old_value": 12, "new_value": 14, "note": "..."}`.
The host sets `{"status": "accepted"}` or `"rejected"` with `PATCH corrections?id=eq.<uuid>`, applies the change on the phone and syncs again.
Accepting does not change the stats by itself.

## Video

### Upload

1. Call `create-upload`:

   ```json
   {"match_id": "...", "highlight_id": "...", "purpose": "share", "content_type": "video/mp4", "size_bytes": 28400000}
   ```

   Reply: `{"clip_id": "...", "upload_url": "...", "headers": {"content-type": "video/mp4"}, "expires_in": 600}`
2. `PUT` the file to `upload_url` with exactly those headers. The link accepts only that size and type.
3. Call `finish-upload` with `{"clip_id": "..."}`. Until then the clip cannot be used, and it is deleted after 24 hours.

| `purpose` | For | Kept | Limit per user, last 30 days |
|---|---|---|---|
| `share` | A finished highlight for a public link | 90 days | 20 |
| `relay` | One raw angle, for a player whose phone left early | 7 days | 60 |

Files can be up to 100 MB, `video/mp4` or `video/quicktime`.
Sync the match before uploading, so the highlight exists.

Errors: `match_not_found` `highlight_not_found` `file_too_large` `upload_limit_reached` `removed_by_participant` `file_not_uploaded` `wrong_file`

### Use

| Function | Body | Reply | Who |
|---|---|---|---|
| `download-clip` | `{"clip_id": "..."}` | `{"video_url", "content_type", "size_bytes", "expires_in"}` | Anyone in the match |
| `create-share` | `{"clip_id": "...", "show_names": false}` | `{"url", "link_id", "expires_at"}` | The clip's owner |
| `revoke-share` | `{"clip_id": "..."}` | `{"result": "links_revoked"}` or `"clip_removed"` | See below |
| `report-clip` | `{"clip_id": "...", "reason": "..."}` | `{"result": "reported"}` | Anyone in the match |

- **Save the share `url` on the phone.** It cannot be read again. A clip can have 5 working links.
- **`revoke-share` depends on who calls it.** The owner turns off all links and keeps the clip. Any other player removes the clip,
  its video and its links for good, and that highlight can't be uploaded again. Ask them to confirm first.
- After the owner revokes a link, someone who already had the page open can keep watching for up to 15 minutes.
- The owner deletes a clip with `DELETE clips?id=eq.<uuid>`. Its links stop at once and its video goes that night.
- Report reasons: `i_am_in_this` `child` `harassment` `nudity` `violence` `other`. Optional `details`, up to 1,000 characters.

## Share page

These calls come from the page's server, never from the visitor's browser.

| Function | Header | Body |
|---|---|---|
| `open-share` | `x-share-page-key: <SHARE_PAGE_KEY>` | `{"token": "<last part of the link>"}` |
| `report-clip` | none | `{"token": "...", "reason": "...", "details": "..."}` |

`open-share` replies with `title`, `sport`, `format`, `kind`, `played_on`, `score`, `players` (empty unless the owner chose to show names),
`video_url` (valid 15 minutes) and `link_expires_at`. A wrong, expired or revoked link gives `404 link_not_valid`.

The page's server should limit how often one visitor can call it, and ask search engines not to index shared clips.

## Going live

Steps 1, 3, 5, 6 and 7 were done on 2026-12-29 for the hosted project `wpbsqrokplxlpcxiufbq`, so its four migrations must not be edited.
The hosted sign-in settings are set too. Still open: steps 2, 4, 8 and 9. `SHARE_BASE_URL` is a placeholder until the share page exists.

1. **Supabase:** create a project, then `supabase link` and `supabase db push --remote`.
   Without `--remote` it only changes the local database. Add `--dry-run` to preview. Seed data is not sent.
   Compare the settings in `backend/supabase/config.jsonc` with the hosted project using `supabase config diff`: email confirmation on, 10-character passwords, site address `rallytally://auth`.
   Do not run `supabase config push` with the whole file: some hosted defaults are stricter than the local ones.
2. **Email:** add your own email sender. Supabase's built-in one is only meant for testing.
3. **Cloudflare R2:** create a private bucket and an access key limited to it. Then run
   `deno run -A --env-file=<your settings file> backend/scripts/check-storage.ts`.
   This matters: size limits on upload links are confirmed against the local stand-in, not yet against R2.
4. **R2 safety net:** add bucket rules that delete `relay/` after 8 days and `clips/` after 92 days, in case cleanup ever stops.
5. **Secrets:** fill in `backend/.env` (git ignores it) with every name in `backend/.env.example` except `R2_PUBLIC_ENDPOINT`,
   then run `supabase secrets set --env-file .env` from `backend/`.
   Make the two keys with `openssl rand -hex 32`.
6. **Functions:** `supabase functions deploy`.
7. **Nightly job:** in the SQL editor, run `select vault.create_secret('<project address>', 'project_url');` and
   `select vault.create_secret('<CRON_KEY>', 'cron_key');`. Check the function's log the next day.
8. **Sign in with Apple:** turn it on in Supabase. Apple also requires apps to revoke its tokens when an account is deleted.
   `delete-account` does not do that yet, because it needs your Apple key.
9. **Reports:** nothing alerts you to new rows in `reports` yet. Decide how you will see them before opening to the public.
