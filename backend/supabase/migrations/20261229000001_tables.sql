-- RallyTally tables.
--
-- Naming: `public` is reachable through the API (only where a later migration grants it).
-- `private` is never exposed. Anything a client must not see or call belongs there.

create schema if not exists private;
revoke all on schema private from public;

create extension if not exists pgcrypto with schema extensions;

-- ---------------------------------------------------------------------------
-- Limits, kept in one row so they can be tuned without a deploy
-- ---------------------------------------------------------------------------
create table private.limits (
  only_row               boolean primary key default true check (only_row),
  max_file_bytes         bigint   not null default 100 * 1024 * 1024,
  shares_per_30_days     integer  not null default 20,
  relays_per_30_days     integer  not null default 60,
  new_matches_per_day    integer  not null default 50,
  active_links_per_clip  integer  not null default 5,
  reports_per_link       integer  not null default 50,
  share_lifetime         interval not null default '90 days',
  relay_lifetime         interval not null default '7 days',
  pending_lifetime       interval not null default '24 hours',
  invite_lifetime        interval not null default '7 days'
);
insert into private.limits default values;

-- ---------------------------------------------------------------------------
-- People
-- ---------------------------------------------------------------------------
create table public.profiles (
  id                  uuid primary key references auth.users (id) on delete cascade,
  display_name        text not null default 'Player'
                        check (display_name = btrim(display_name) and char_length(display_name) between 1 and 40),
  playing_hand        text check (playing_hand in ('left', 'right')),
  adult_confirmed_at  timestamptz,
  created_at          timestamptz not null default now(),
  updated_at          timestamptz not null default now()
);
comment on column public.profiles.adult_confirmed_at is 'Set only by confirm_adult(). Required before creating or joining a match.';

create table public.consents (
  id          uuid primary key default gen_random_uuid(),
  user_id     uuid not null default auth.uid() references public.profiles (id) on delete cascade,
  kind        text not null check (kind in ('adult', 'terms', 'filming', 'training_video')),
  version     text not null check (char_length(version) between 1 and 40),
  granted     boolean not null,
  created_at  timestamptz not null default now()
);
comment on table public.consents is 'History only: a change of mind is a new row, so nothing is ever edited.';
create index consents_user_idx on public.consents (user_id, kind, created_at desc);

create table public.blocks (
  blocker_id  uuid not null default auth.uid() references public.profiles (id) on delete cascade,
  blocked_id  uuid not null references public.profiles (id) on delete cascade,
  created_at  timestamptz not null default now(),
  primary key (blocker_id, blocked_id),
  check (blocker_id <> blocked_id)
);
create index blocks_blocked_idx on public.blocks (blocked_id);

-- ---------------------------------------------------------------------------
-- Matches. The phone creates every id here, so a match exists before it is online.
-- ---------------------------------------------------------------------------
create table public.matches (
  id                uuid primary key,
  host_id           uuid references public.profiles (id) on delete set null,
  sport             text not null check (sport in ('tennis', 'soccer')),
  format            text not null,
  started_at        timestamptz not null,
  ended_at          timestamptz,
  venue_name        text check (char_length(venue_name) between 1 and 80),
  surface_length_m  numeric(5, 2) check (surface_length_m between 5 and 130),
  surface_width_m   numeric(5, 2) check (surface_width_m between 5 and 100),
  score             jsonb not null default '{}' check (jsonb_typeof(score) = 'object' and octet_length(score::text) <= 8192),
  revision          integer not null check (revision >= 1),
  created_at        timestamptz not null default now(),
  updated_at        timestamptz not null default now(),
  check (ended_at is null or ended_at >= started_at),
  check (
    (sport = 'tennis' and format in ('singles', 'doubles'))
    or (sport = 'soccer' and format ~ '^[1-8]v[1-8]$')
  )
);
comment on column public.matches.host_id is 'Empty after the host deletes their account. The match is then read-only.';
comment on column public.matches.revision is 'Set by the host phone. A lower number never overwrites a higher one.';
create index matches_host_idx on public.matches (host_id, started_at desc);

create table public.match_players (
  match_id      uuid not null references public.matches (id) on delete cascade,
  id            uuid not null,
  user_id       uuid references public.profiles (id) on delete set null,
  display_name  text not null check (display_name = btrim(display_name) and char_length(display_name) between 1 and 40),
  side          smallint not null check (side in (1, 2)),
  joined_at     timestamptz,
  erased_at     timestamptz,
  primary key (match_id, id),
  unique (match_id, user_id)
);
comment on column public.match_players.user_id is 'Empty for guests. Only the person themselves can fill it, by redeeming an invite.';
comment on column public.match_players.erased_at is 'This player deleted their account. Their old name must never be written back.';
create index match_players_user_idx on public.match_players (user_id);

create table public.match_invites (
  id          uuid primary key default gen_random_uuid(),
  match_id    uuid not null,
  player_id   uuid not null,
  token_hash  bytea not null unique,
  created_at  timestamptz not null default now(),
  expires_at  timestamptz not null,
  used_at     timestamptz,
  foreign key (match_id, player_id) references public.match_players (match_id, id) on delete cascade
);
comment on table public.match_invites is 'Holds only a hash, so a leaked database does not leak usable invites.';
create index match_invites_player_idx on public.match_invites (match_id, player_id);

create table public.match_stats (
  match_id    uuid not null,
  player_id   uuid not null,
  stats       jsonb not null check (jsonb_typeof(stats) = 'object' and octet_length(stats::text) <= 16384),
  updated_at  timestamptz not null default now(),
  primary key (match_id, player_id),
  foreign key (match_id, player_id) references public.match_players (match_id, id) on delete cascade
);

create table public.match_details (
  match_id        uuid primary key references public.matches (id) on delete cascade,
  format_version  integer not null check (format_version >= 1),
  payload_gzip    bytea not null check (octet_length(payload_gzip) between 1 and 2 * 1024 * 1024),
  updated_at      timestamptz not null default now()
);
comment on table public.match_details is 'Every point and shot as one gzip JSON file. Must refer to players by id, never by name.';

create table public.highlights (
  match_id            uuid not null references public.matches (id) on delete cascade,
  id                  uuid not null,
  player_id           uuid,
  kind                text not null check (kind in ('rally', 'serve', 'winner', 'goal', 'save', 'tapped', 'other')),
  title               text not null check (char_length(title) between 1 and 80),
  at_ms               integer not null check (at_ms >= 0),
  angles              jsonb not null default '[]'
                        check (jsonb_typeof(angles) = 'array' and jsonb_array_length(angles) <= 4 and octet_length(angles::text) <= 4096),
  sharing_blocked_at  timestamptz,
  primary key (match_id, id),
  foreign key (match_id, player_id) references public.match_players (match_id, id) on delete set null (player_id)
);
comment on column public.highlights.angles is 'Which phones were used, in replay order.';
comment on column public.highlights.sharing_blocked_at is 'A participant had this clip removed, so it cannot be uploaded again.';

-- ---------------------------------------------------------------------------
-- Video files in R2
-- ---------------------------------------------------------------------------
create table public.clips (
  id            uuid primary key default gen_random_uuid(),
  match_id      uuid not null references public.matches (id) on delete cascade,
  highlight_id  uuid,
  owner_id      uuid not null references public.profiles (id) on delete cascade,
  purpose       text not null check (purpose in ('share', 'relay')),
  storage_key   text not null unique,
  content_type  text not null check (content_type in ('video/mp4', 'video/quicktime')),
  size_bytes    bigint not null check (size_bytes > 0),
  status        text not null default 'pending' check (status in ('pending', 'ready')),
  created_at    timestamptz not null default now(),
  ready_at      timestamptz,
  expires_at    timestamptz not null,
  foreign key (match_id, highlight_id) references public.highlights (match_id, id) on delete set null (highlight_id)
);
comment on column public.clips.purpose is 'share: a finished highlight for a public link. relay: one raw angle for another player in the match.';
create index clips_match_idx on public.clips (match_id);
create index clips_owner_idx on public.clips (owner_id, purpose, created_at desc);
create index clips_expiry_idx on public.clips (expires_at);

create table public.share_links (
  id          uuid primary key default gen_random_uuid(),
  clip_id     uuid not null references public.clips (id) on delete cascade,
  created_by  uuid not null references public.profiles (id) on delete cascade,
  token_hash  bytea not null unique,
  show_names  boolean not null default false,
  created_at  timestamptz not null default now(),
  expires_at  timestamptz not null,
  revoked_at  timestamptz
);
create index share_links_clip_idx on public.share_links (clip_id);

-- Files waiting to be deleted from R2. Filled by a trigger, so every way a clip can disappear
-- (expiry, match deleted, account deleted) also removes the video.
create table private.file_deletions (
  storage_key  text primary key,
  not_before   timestamptz not null default now(),
  attempts     integer not null default 0,
  last_error   text,
  queued_at    timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- Corrections and safety
-- ---------------------------------------------------------------------------
create table public.corrections (
  id          uuid primary key default gen_random_uuid(),
  match_id    uuid not null references public.matches (id) on delete cascade,
  user_id     uuid not null default auth.uid() references public.profiles (id) on delete cascade,
  player_id   uuid,
  field       text not null check (char_length(field) between 1 and 80),
  old_value   jsonb check (octet_length(old_value::text) <= 2048),
  new_value   jsonb not null check (octet_length(new_value::text) <= 2048),
  note        text check (char_length(note) <= 500),
  status      text not null default 'open' check (status in ('open', 'accepted', 'rejected')),
  created_at  timestamptz not null default now(),
  foreign key (match_id, player_id) references public.match_players (match_id, id) on delete set null (player_id)
);
create index corrections_match_idx on public.corrections (match_id, status);

create table public.reports (
  id             uuid primary key default gen_random_uuid(),
  clip_id        uuid references public.clips (id) on delete set null,
  share_link_id  uuid references public.share_links (id) on delete set null,
  match_id       uuid references public.matches (id) on delete set null,
  reporter_id    uuid references public.profiles (id) on delete set null,
  reason         text not null check (reason in ('i_am_in_this', 'child', 'harassment', 'nudity', 'violence', 'other')),
  details        text check (char_length(details) <= 1000),
  status         text not null default 'open' check (status in ('open', 'closed')),
  created_at     timestamptz not null default now()
);
create index reports_open_idx on public.reports (created_at) where status = 'open';
create index reports_link_idx on public.reports (share_link_id);
