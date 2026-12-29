-- Who can see and change what.
--
-- Two locks protect every table. Grants decide which columns and actions a role can ever use;
-- row-level security decides which rows. Most writes go through functions in the next migration.

-- ---------------------------------------------------------------------------
-- Start from nothing. Hosted projects may grant access to new objects by default.
-- ---------------------------------------------------------------------------
revoke all on all tables in schema public from anon, authenticated;
revoke all on all functions in schema public from public, anon, authenticated;
alter default privileges in schema public revoke all on tables from anon, authenticated;
alter default privileges in schema public revoke all on functions from public, anon, authenticated;
alter default privileges revoke execute on functions from public;

grant usage on schema public to anon, authenticated, service_role;
grant all on all tables in schema public to service_role;

-- ---------------------------------------------------------------------------
-- Questions the rules below ask. "security definer" lets them look past row-level security,
-- which avoids rules that would otherwise call each other forever.
-- ---------------------------------------------------------------------------
create function private.is_host(p_match uuid, p_user uuid)
returns boolean language sql stable security definer set search_path = '' as $$
  select exists (select 1 from public.matches m where m.id = p_match and m.host_id = p_user);
$$;

create function private.is_participant(p_match uuid, p_user uuid)
returns boolean language sql stable security definer set search_path = '' as $$
  select private.is_host(p_match, p_user)
      or exists (select 1 from public.match_players p where p.match_id = p_match and p.user_id = p_user);
$$;

create function private.is_blocked(p_a uuid, p_b uuid)
returns boolean language sql stable security definer set search_path = '' as $$
  select exists (
    select 1 from public.blocks b
    where (b.blocker_id = p_a and b.blocked_id = p_b) or (b.blocker_id = p_b and b.blocked_id = p_a)
  );
$$;

create function private.shares_match(p_a uuid, p_b uuid)
returns boolean language sql stable security definer set search_path = '' as $$
  with mine as (
    select m.id from public.matches m where m.host_id = p_a
    union
    select p.match_id from public.match_players p where p.user_id = p_a
  )
  select exists (select 1 from mine join public.matches m on m.id = mine.id where m.host_id = p_b)
      or exists (select 1 from mine join public.match_players p on p.match_id = mine.id where p.user_id = p_b);
$$;

create function private.can_see_clip(p_clip uuid, p_user uuid)
returns boolean language sql stable security definer set search_path = '' as $$
  select exists (
    select 1 from public.clips c
    where c.id = p_clip and (c.owner_id = p_user or private.is_participant(c.match_id, p_user))
  );
$$;

-- Rules run as the signed-in user, so that role must be able to call them. The `private` schema
-- is not exposed, so none of these can be called through the API.
grant usage on schema private to authenticated;
grant execute on function
  private.is_host(uuid, uuid), private.is_participant(uuid, uuid), private.is_blocked(uuid, uuid),
  private.shares_match(uuid, uuid), private.can_see_clip(uuid, uuid)
  to authenticated;

-- ---------------------------------------------------------------------------
-- Row-level security on every table, including the private ones
-- ---------------------------------------------------------------------------
alter table private.limits         enable row level security;
alter table private.file_deletions enable row level security;
alter table public.profiles        enable row level security;
alter table public.consents        enable row level security;
alter table public.blocks          enable row level security;
alter table public.matches         enable row level security;
alter table public.match_players   enable row level security;
alter table public.match_invites   enable row level security;
alter table public.match_stats     enable row level security;
alter table public.match_details   enable row level security;
alter table public.highlights      enable row level security;
alter table public.clips           enable row level security;
alter table public.share_links     enable row level security;
alter table public.corrections     enable row level security;
alter table public.reports         enable row level security;

-- Profiles: yourself, and people you have played with unless either of you blocked the other.
-- The age confirmation is left out of the readable columns; my_account() returns your own.
grant select (id, display_name, playing_hand, created_at) on public.profiles to authenticated;
grant update (display_name, playing_hand) on public.profiles to authenticated;
create policy "read self and people played with" on public.profiles for select to authenticated
  using (
    id = (select auth.uid())
    or (private.shares_match((select auth.uid()), id) and not private.is_blocked((select auth.uid()), id))
  );
create policy "edit own profile" on public.profiles for update to authenticated
  using (id = (select auth.uid())) with check (id = (select auth.uid()));

-- Consents: add and read your own. Never edit. "adult" goes through confirm_adult().
grant select, insert (kind, version, granted) on public.consents to authenticated;
create policy "read own consents" on public.consents for select to authenticated
  using (user_id = (select auth.uid()));
create policy "add own consents" on public.consents for insert to authenticated
  with check (user_id = (select auth.uid()) and kind <> 'adult');

-- Blocks: entirely your own. The blocked person is never told.
grant select, insert (blocked_id), delete on public.blocks to authenticated;
create policy "read own blocks" on public.blocks for select to authenticated
  using (blocker_id = (select auth.uid()));
create policy "add own blocks" on public.blocks for insert to authenticated
  with check (blocker_id = (select auth.uid()));
create policy "remove own blocks" on public.blocks for delete to authenticated
  using (blocker_id = (select auth.uid()));

-- Matches: participants read, the host deletes. Writing goes through sync_match().
grant select, delete on public.matches to authenticated;
create policy "participants read matches" on public.matches for select to authenticated
  using (host_id = (select auth.uid()) or private.is_participant(id, (select auth.uid())));
create policy "host deletes match" on public.matches for delete to authenticated
  using (host_id = (select auth.uid()));

grant select on public.match_players, public.match_stats, public.match_details, public.highlights to authenticated;
create policy "participants read players" on public.match_players for select to authenticated
  using (private.is_participant(match_id, (select auth.uid())));
create policy "participants read stats" on public.match_stats for select to authenticated
  using (private.is_participant(match_id, (select auth.uid())));
create policy "participants read details" on public.match_details for select to authenticated
  using (private.is_participant(match_id, (select auth.uid())));
create policy "participants read highlights" on public.highlights for select to authenticated
  using (private.is_participant(match_id, (select auth.uid())));

-- Clips: participants can see that a clip exists, because they may ask for its removal.
-- storage_key is not readable. Deleting your own clip also queues its video for deletion.
grant select (id, match_id, highlight_id, owner_id, purpose, content_type, size_bytes, status, created_at, ready_at, expires_at)
  on public.clips to authenticated;
grant delete on public.clips to authenticated;
create policy "participants read clips" on public.clips for select to authenticated
  using (owner_id = (select auth.uid()) or private.is_participant(match_id, (select auth.uid())));
create policy "owner deletes clip" on public.clips for delete to authenticated
  using (owner_id = (select auth.uid()));

grant select (id, clip_id, created_by, show_names, created_at, expires_at, revoked_at) on public.share_links to authenticated;
create policy "participants see which clips are shared" on public.share_links for select to authenticated
  using (private.can_see_clip(clip_id, (select auth.uid())));

-- Corrections: any participant suggests, the host decides.
grant select, insert (match_id, player_id, field, old_value, new_value, note), update (status)
  on public.corrections to authenticated;
create policy "participants read corrections" on public.corrections for select to authenticated
  using (private.is_participant(match_id, (select auth.uid())));
create policy "participants add corrections" on public.corrections for insert to authenticated
  with check (user_id = (select auth.uid()) and private.is_participant(match_id, (select auth.uid())));
create policy "host decides corrections" on public.corrections for update to authenticated
  using (private.is_host(match_id, (select auth.uid())))
  with check (private.is_host(match_id, (select auth.uid())));

-- No grants and no policies for match_invites and reports: only server code touches them.
