-- Database functions. Each call is one transaction: it fully succeeds or changes nothing.
--
-- Part 1 is called by the iPhone app with the user's login.
-- Part 2 is called only by Edge Functions with the server key, and takes the user id as an argument.

-- Fail with a short code the app can act on, and a matching HTTP status.
create function private.fail(p_code text, p_status integer)
returns void language plpgsql set search_path = '' as $$
begin
  raise exception using errcode = 'PT' || p_status, message = p_code;
end;
$$;

create function private.require_adult(p_user uuid)
returns void language plpgsql stable security definer set search_path = '' as $$
begin
  if p_user is null then
    perform private.fail('not_signed_in', 401);
  end if;
  if not exists (select 1 from public.profiles where id = p_user and adult_confirmed_at is not null) then
    perform private.fail('age_not_confirmed', 403);
  end if;
end;
$$;

create function private.hash_token(p_token text)
returns bytea language sql immutable set search_path = '' as $$
  select extensions.digest(p_token, 'sha256');
$$;

-- ---------------------------------------------------------------------------
-- Triggers
-- ---------------------------------------------------------------------------
create function private.create_profile()
returns trigger language plpgsql security definer set search_path = '' as $$
begin
  insert into public.profiles (id) values (new.id);
  return new;
end;
$$;
create trigger create_profile after insert on auth.users
  for each row execute function private.create_profile();

create function private.touch_updated_at()
returns trigger language plpgsql set search_path = '' as $$
begin
  new.updated_at := now();
  return new;
end;
$$;
create trigger touch before update on public.profiles
  for each row execute function private.touch_updated_at();

-- An unfinished upload could still arrive while its link is valid (10 minutes), so wait for the
-- link to die before deleting. Otherwise the video could land after we deleted it.
create function private.queue_file_deletion()
returns trigger language plpgsql security definer set search_path = '' as $$
begin
  insert into private.file_deletions (storage_key, not_before)
  values (old.storage_key,
          case when old.status = 'pending' then greatest(now(), old.created_at + interval '15 minutes') else now() end)
  on conflict (storage_key) do nothing;
  return old;
end;
$$;
create trigger queue_file_deletion after delete on public.clips
  for each row execute function private.queue_file_deletion();

-- ===========================================================================
-- Part 1: called by the app
-- ===========================================================================

create function public.confirm_adult(p_version text)
returns void language plpgsql security definer set search_path = '' as $$
declare
  v_user uuid := auth.uid();
begin
  update public.profiles set adult_confirmed_at = coalesce(adult_confirmed_at, now()) where id = v_user;
  if not found then
    perform private.fail('not_signed_in', 401);
  end if;
  insert into public.consents (user_id, kind, version, granted) values (v_user, 'adult', p_version, true);
end;
$$;

create function public.my_account()
returns jsonb language plpgsql stable security definer set search_path = '' as $$
declare
  v_user   uuid := auth.uid();
  v_result jsonb;
begin
  select jsonb_build_object(
           'id', p.id,
           'display_name', p.display_name,
           'playing_hand', p.playing_hand,
           'adult_confirmed', p.adult_confirmed_at is not null,
           'shares_used', private.uploads_used(p.id, 'share'),
           'shares_allowed', l.shares_per_30_days)
    into v_result
    from public.profiles p cross join private.limits l
   where p.id = v_user;
  if v_result is null then
    perform private.fail('not_signed_in', 401);
  end if;
  return v_result;
end;
$$;

-- Save a whole match. The host phone may call this as often as it likes.
create function public.sync_match(p_match jsonb)
returns jsonb language plpgsql security definer set search_path = '' as $$
declare
  v_user      uuid := auth.uid();
  v_id        uuid := (p_match ->> 'id')::uuid;
  v_revision  integer := (p_match ->> 'revision')::integer;
  v_players   jsonb := coalesce(p_match -> 'players', '[]');
  v_stats     jsonb := coalesce(p_match -> 'stats', '[]');
  v_highlights jsonb := coalesce(p_match -> 'highlights', '[]');
  v_details   jsonb := nullif(p_match -> 'details', 'null');
  v_existing  public.matches%rowtype;
  v_me        uuid;
begin
  perform private.require_adult(v_user);

  if v_id is null or v_revision is null or v_revision < 1
     or jsonb_typeof(v_players) <> 'array' or jsonb_typeof(v_stats) <> 'array' or jsonb_typeof(v_highlights) <> 'array' then
    perform private.fail('invalid_match', 400);
  end if;
  if octet_length(p_match::text) > 4 * 1024 * 1024 then
    perform private.fail('match_too_large', 413);
  end if;
  if jsonb_array_length(v_players) not between 1 and (case when p_match ->> 'sport' = 'tennis' then 4 else 24 end) then
    perform private.fail('wrong_player_count', 400);
  end if;
  if jsonb_array_length(v_highlights) > 200 then
    perform private.fail('too_many_highlights', 400);
  end if;

  -- Two syncs of the same match wait for each other, even before the match exists.
  perform pg_advisory_xact_lock(hashtextextended('match:' || v_id, 0));
  select * into v_existing from public.matches where id = v_id;

  if found then
    if v_existing.host_id is distinct from v_user then
      perform private.fail('not_host', 403);
    end if;
    if v_revision < v_existing.revision then
      return jsonb_build_object('status', 'stale', 'revision', v_existing.revision);
    end if;
    if v_revision = v_existing.revision then
      return jsonb_build_object('status', 'unchanged', 'revision', v_existing.revision);
    end if;
  else
    perform pg_advisory_xact_lock(hashtextextended('new_match:' || v_user, 0));
    if (select count(*) from public.matches where host_id = v_user and created_at > now() - interval '1 day')
       >= (select new_matches_per_day from private.limits) then
      perform private.fail('too_many_matches', 429);
    end if;
  end if;

  insert into public.matches as m
    (id, host_id, sport, format, started_at, ended_at, venue_name, surface_length_m, surface_width_m, score, revision)
  values (
    v_id, v_user, p_match ->> 'sport', p_match ->> 'format',
    (p_match ->> 'started_at')::timestamptz, (p_match ->> 'ended_at')::timestamptz,
    p_match ->> 'venue_name', (p_match ->> 'surface_length_m')::numeric, (p_match ->> 'surface_width_m')::numeric,
    coalesce(p_match -> 'score', '{}'), v_revision)
  on conflict (id) do update set
    sport = excluded.sport, format = excluded.format, started_at = excluded.started_at, ended_at = excluded.ended_at,
    venue_name = excluded.venue_name, surface_length_m = excluded.surface_length_m, surface_width_m = excluded.surface_width_m,
    score = excluded.score, revision = excluded.revision, updated_at = now();

  -- Players. The host can name guests and mark one spot as themselves. They can never attach
  -- someone else's account: that takes an invite.
  if (select count(*) from jsonb_array_elements(v_players) e where (e ->> 'is_me')::boolean) > 1 then
    perform private.fail('more_than_one_me', 400);
  end if;
  select (e ->> 'id')::uuid into v_me from jsonb_array_elements(v_players) e where (e ->> 'is_me')::boolean;
  if exists (select 1 from public.match_players p
             where p.match_id = v_id and p.id = v_me and (p.erased_at is not null or (p.user_id is not null and p.user_id <> v_user))) then
    perform private.fail('spot_taken', 409);
  end if;

  delete from public.match_players p
   where p.match_id = v_id and p.id not in (select (e ->> 'id')::uuid from jsonb_array_elements(v_players) e);
  update public.match_players p set user_id = null, joined_at = null
   where p.match_id = v_id and p.user_id = v_user and p.id is distinct from v_me;

  insert into public.match_players as p (match_id, id, user_id, display_name, side, joined_at)
  select v_id, (e ->> 'id')::uuid,
         case when (e ->> 'id')::uuid = v_me then v_user end,
         case when (e ->> 'id')::uuid = v_me then (select display_name from public.profiles where id = v_user) else btrim(e ->> 'name') end,
         (e ->> 'side')::smallint,
         case when (e ->> 'id')::uuid = v_me then now() end
    from jsonb_array_elements(v_players) e
  on conflict (match_id, id) do update set
    side = excluded.side,
    user_id = coalesce(p.user_id, excluded.user_id),
    joined_at = coalesce(p.joined_at, excluded.joined_at),
    -- A joined or deleted player's name is theirs, not the host's.
    display_name = case when p.erased_at is not null or (p.user_id is not null and p.user_id <> v_user)
                        then p.display_name else excluded.display_name end;

  delete from public.match_stats s where s.match_id = v_id;
  insert into public.match_stats (match_id, player_id, stats)
  select v_id, (e ->> 'player_id')::uuid, e -> 'stats' from jsonb_array_elements(v_stats) e;

  -- A highlight someone had removed stays on record, so the block survives later syncs.
  delete from public.highlights h
   where h.match_id = v_id and h.sharing_blocked_at is null
     and h.id not in (select (e ->> 'id')::uuid from jsonb_array_elements(v_highlights) e);
  insert into public.highlights (match_id, id, player_id, kind, title, at_ms, angles)
  select v_id, (e ->> 'id')::uuid, (e ->> 'player_id')::uuid, e ->> 'kind', e ->> 'title', (e ->> 'at_ms')::integer, coalesce(e -> 'angles', '[]')
    from jsonb_array_elements(v_highlights) e
  on conflict (match_id, id) do update set
    player_id = excluded.player_id, kind = excluded.kind, title = excluded.title, at_ms = excluded.at_ms, angles = excluded.angles;

  if v_details is not null then
    insert into public.match_details (match_id, format_version, payload_gzip)
    values (v_id, (v_details ->> 'format_version')::integer, decode(v_details ->> 'gzip_base64', 'base64'))
    on conflict (match_id) do update set
      format_version = excluded.format_version, payload_gzip = excluded.payload_gzip, updated_at = now();
  end if;

  return jsonb_build_object('status', 'saved', 'revision', v_revision);
end;
$$;

-- Make an invite for one guest spot. The code is shown once; a new one replaces the old one.
create function public.create_invite(p_match uuid, p_player uuid)
returns jsonb language plpgsql security definer set search_path = '' as $$
declare
  v_user    uuid := auth.uid();
  v_player  public.match_players%rowtype;
  v_token   text := translate(encode(extensions.gen_random_bytes(24), 'base64'), '+/=', '-_');
  v_expires timestamptz;
begin
  perform private.require_adult(v_user);
  if not private.is_host(p_match, v_user) then
    perform private.fail('not_host', 403);
  end if;
  select * into v_player from public.match_players where match_id = p_match and id = p_player for update;
  if not found then
    perform private.fail('player_not_found', 404);
  end if;
  if v_player.user_id is not null or v_player.erased_at is not null then
    perform private.fail('spot_taken', 409);
  end if;

  delete from public.match_invites where match_id = p_match and player_id = p_player and used_at is null;
  insert into public.match_invites (match_id, player_id, token_hash, expires_at)
  select p_match, p_player, private.hash_token(v_token), now() + l.invite_lifetime from private.limits l
  returning expires_at into v_expires;
  return jsonb_build_object('token', v_token, 'expires_at', v_expires);
end;
$$;

create function public.join_match(p_token text)
returns jsonb language plpgsql security definer set search_path = '' as $$
declare
  v_user   uuid := auth.uid();
  v_invite public.match_invites%rowtype;
  v_host   uuid;
begin
  perform private.require_adult(v_user);
  -- The lock makes two people using one invite take turns, so only the first gets the spot.
  select * into v_invite from public.match_invites where token_hash = private.hash_token(p_token) for update;
  -- Wrong, used and expired codes all look the same, so guessing teaches nothing.
  if not found or v_invite.used_at is not null or v_invite.expires_at <= now() then
    perform private.fail('invite_not_valid', 404);
  end if;
  select host_id into v_host from public.matches where id = v_invite.match_id;
  if v_host is null or private.is_blocked(v_user, v_host) then
    perform private.fail('invite_not_valid', 404);
  end if;
  if private.is_participant(v_invite.match_id, v_user) then
    perform private.fail('already_in_match', 409);
  end if;

  update public.match_players
     set user_id = v_user, joined_at = now(),
         display_name = (select display_name from public.profiles where id = v_user)
   where match_id = v_invite.match_id and id = v_invite.player_id and user_id is null and erased_at is null;
  if not found then
    perform private.fail('spot_taken', 409);
  end if;
  update public.match_invites set used_at = now() where id = v_invite.id;
  return jsonb_build_object('match_id', v_invite.match_id, 'player_id', v_invite.player_id);
end;
$$;

-- ===========================================================================
-- Part 2: called by Edge Functions
-- ===========================================================================

create function private.uploads_used(p_user uuid, p_purpose text)
returns bigint language sql stable security definer set search_path = '' as $$
  select count(*) from public.clips
   where owner_id = p_user and purpose = p_purpose and created_at > now() - interval '30 days';
$$;

-- Check every limit and reserve a place for one video.
create function public.reserve_upload(p_user uuid, p_match uuid, p_highlight uuid, p_purpose text, p_content_type text, p_size bigint)
returns jsonb language plpgsql security definer set search_path = '' as $$
declare
  v_limits  private.limits%rowtype;
  v_blocked timestamptz;
  v_id      uuid := gen_random_uuid();
  v_key     text;
begin
  perform private.require_adult(p_user);
  select * into v_limits from private.limits;
  if p_purpose not in ('share', 'relay') or p_content_type not in ('video/mp4', 'video/quicktime') or p_size < 1 then
    perform private.fail('invalid_upload', 400);
  end if;
  if p_size > v_limits.max_file_bytes then
    perform private.fail('file_too_large', 413);
  end if;
  if not private.is_participant(p_match, p_user) then
    perform private.fail('match_not_found', 404);
  end if;
  select sharing_blocked_at into v_blocked from public.highlights where match_id = p_match and id = p_highlight;
  if not found then
    perform private.fail('highlight_not_found', 404);
  end if;
  if v_blocked is not null then
    perform private.fail('removed_by_participant', 403);
  end if;

  -- One reservation at a time per user, so parallel requests cannot slip past the limit.
  perform pg_advisory_xact_lock(hashtextextended('upload:' || p_user, 0));
  if private.uploads_used(p_user, p_purpose)
     >= (case p_purpose when 'share' then v_limits.shares_per_30_days else v_limits.relays_per_30_days end) then
    perform private.fail('upload_limit_reached', 429);
  end if;

  -- The file name holds no user or match id, so a leaked link says nothing about who is in it.
  v_key := case p_purpose when 'share' then 'clips/' else 'relay/' end || v_id
        || case p_content_type when 'video/mp4' then '.mp4' else '.mov' end;
  insert into public.clips (id, match_id, highlight_id, owner_id, purpose, storage_key, content_type, size_bytes, expires_at)
  values (v_id, p_match, p_highlight, p_user, p_purpose, v_key, p_content_type, p_size, now() + v_limits.pending_lifetime);
  return jsonb_build_object('clip_id', v_id, 'storage_key', v_key);
end;
$$;

create function public.complete_upload(p_user uuid, p_clip uuid)
returns jsonb language plpgsql security definer set search_path = '' as $$
declare
  v_expires timestamptz;
begin
  update public.clips c
     set status = 'ready', ready_at = now(),
         expires_at = now() + case c.purpose when 'share' then l.share_lifetime else l.relay_lifetime end
    from private.limits l
   where c.id = p_clip and c.owner_id = p_user and c.status = 'pending'
  returning c.expires_at into v_expires;
  if not found then
    -- Finishing twice is fine; finishing something that is gone is not.
    select expires_at into v_expires from public.clips where id = p_clip and owner_id = p_user and status = 'ready';
    if not found then
      perform private.fail('clip_not_found', 404);
    end if;
  end if;
  return jsonb_build_object('clip_id', p_clip, 'status', 'ready', 'expires_at', v_expires);
end;
$$;

create function public.resolve_clip(p_user uuid, p_clip uuid)
returns jsonb language plpgsql stable security definer set search_path = '' as $$
declare
  v_clip public.clips%rowtype;
begin
  select * into v_clip from public.clips where id = p_clip and status = 'ready' and expires_at > now();
  if not found or not private.can_see_clip(p_clip, p_user) then
    perform private.fail('clip_not_found', 404);
  end if;
  return jsonb_build_object('storage_key', v_clip.storage_key, 'content_type', v_clip.content_type, 'size_bytes', v_clip.size_bytes);
end;
$$;

create function public.create_share_link(p_user uuid, p_clip uuid, p_token_hash text, p_show_names boolean)
returns jsonb language plpgsql security definer set search_path = '' as $$
declare
  v_clip public.clips%rowtype;
  v_link public.share_links%rowtype;
begin
  select * into v_clip from public.clips where id = p_clip and owner_id = p_user for update;
  if not found or v_clip.purpose <> 'share' or v_clip.status <> 'ready' or v_clip.expires_at <= now()
     or not private.is_participant(v_clip.match_id, p_user) then
    perform private.fail('clip_not_found', 404);
  end if;
  if (select count(*) from public.share_links where clip_id = p_clip and revoked_at is null)
     >= (select active_links_per_clip from private.limits) then
    perform private.fail('too_many_links', 429);
  end if;
  insert into public.share_links (clip_id, created_by, token_hash, show_names, expires_at)
  values (p_clip, p_user, decode(p_token_hash, 'hex'), p_show_names, v_clip.expires_at)
  returning * into v_link;
  return jsonb_build_object('link_id', v_link.id, 'expires_at', v_link.expires_at);
end;
$$;

-- The owner turns their links off and keeps the clip. Anyone else in the match removes the clip for
-- good: the row goes, the trigger queues the video, and the highlight cannot be uploaded again.
create function public.revoke_share(p_user uuid, p_clip uuid)
returns jsonb language plpgsql security definer set search_path = '' as $$
declare
  v_clip public.clips%rowtype;
begin
  select * into v_clip from public.clips where id = p_clip for update;
  if not found or not (v_clip.owner_id = p_user or private.is_participant(v_clip.match_id, p_user)) then
    perform private.fail('clip_not_found', 404);
  end if;
  if v_clip.owner_id = p_user then
    update public.share_links set revoked_at = now() where clip_id = p_clip and revoked_at is null;
    return jsonb_build_object('result', 'links_revoked');
  end if;
  update public.highlights set sharing_blocked_at = now()
   where match_id = v_clip.match_id and id = v_clip.highlight_id and sharing_blocked_at is null;
  delete from public.clips where match_id = v_clip.match_id and (id = p_clip or highlight_id = v_clip.highlight_id);
  return jsonb_build_object('result', 'clip_removed');
end;
$$;

create function public.resolve_share(p_token_hash text)
returns jsonb language plpgsql stable security definer set search_path = '' as $$
declare
  v_result jsonb;
begin
  select jsonb_build_object(
           'link_id', s.id, 'clip_id', c.id, 'match_id', c.match_id, 'storage_key', c.storage_key, 'content_type', c.content_type,
           'title', h.title, 'kind', h.kind, 'sport', m.sport, 'format', m.format, 'played_on', m.started_at::date, 'score', m.score,
           'expires_at', s.expires_at,
           'players', case when s.show_names then
             (select jsonb_agg(jsonb_build_object('name', p.display_name, 'side', p.side) order by p.side, p.display_name)
                from public.match_players p where p.match_id = m.id)
             else '[]' end)
    into v_result
    from public.share_links s
    join public.clips c on c.id = s.clip_id
    join public.matches m on m.id = c.match_id
    left join public.highlights h on h.match_id = c.match_id and h.id = c.highlight_id
   where s.token_hash = decode(p_token_hash, 'hex')
     and s.revoked_at is null and s.expires_at > now() and c.status = 'ready' and c.expires_at > now();
  if v_result is null then
    perform private.fail('link_not_valid', 404);
  end if;
  return v_result;
end;
$$;

-- Either p_token_hash (someone with the link) or p_user and p_clip (someone in the match).
create function public.record_report(p_token_hash text, p_user uuid, p_clip uuid, p_reason text, p_details text)
returns void language plpgsql security definer set search_path = '' as $$
declare
  v_link  uuid;
  v_clip  uuid := p_clip;
  v_match uuid;
begin
  if p_token_hash is not null then
    select s.id, s.clip_id into v_link, v_clip from public.share_links s where s.token_hash = decode(p_token_hash, 'hex');
  elsif not private.can_see_clip(p_clip, p_user) then
    v_clip := null;
  end if;
  select match_id into v_match from public.clips where id = v_clip;
  if not found then
    perform private.fail('clip_not_found', 404);
  end if;
  -- Past the limit, reports are quietly dropped: there are already plenty to act on.
  if (select count(*) from public.reports where clip_id = v_clip) >= (select reports_per_link from private.limits) then
    return;
  end if;
  insert into public.reports (clip_id, share_link_id, match_id, reporter_id, reason, details)
  values (v_clip, v_link, v_match, p_user, p_reason, p_details);
end;
$$;

-- First half of deleting an account. The Edge Function then deletes the login, which removes the
-- profile and everything that hangs off it. Safe to repeat if the second half fails.
create function public.prepare_account_deletion(p_user uuid)
returns void language plpgsql security definer set search_path = '' as $$
begin
  -- Nobody else has joined: the match is only theirs, so it goes.
  delete from public.matches m
   where m.host_id = p_user
     and not exists (select 1 from public.match_players p where p.match_id = m.id and p.user_id is not null and p.user_id <> p_user);
  update public.match_players
     set user_id = null, joined_at = null, erased_at = now(), display_name = 'Deleted player'
   where user_id = p_user;
  delete from public.clips where owner_id = p_user;
end;
$$;

-- Nightly work, step 1: drop what has expired. The clip trigger queues the videos.
create function public.expire_old_rows()
returns jsonb language plpgsql security definer set search_path = '' as $$
declare
  v_clips integer;
  v_invites integer;
begin
  delete from public.clips where expires_at <= now();
  get diagnostics v_clips = row_count;
  delete from public.match_invites where expires_at <= now() or used_at is not null;
  get diagnostics v_invites = row_count;
  return jsonb_build_object('clips', v_clips, 'invites', v_invites);
end;
$$;

-- Step 2: hand out files to delete. not_before moves forward, so two workers never take the same file
-- and a file whose deletion fails is tried again later.
create function public.take_file_deletions(p_max integer)
returns setof text language sql security definer set search_path = '' as $$
  update private.file_deletions d
     set attempts = d.attempts + 1, not_before = now() + interval '10 minutes'
   where d.storage_key in (
     select storage_key from private.file_deletions
      where not_before <= now() order by not_before limit least(p_max, 500) for update skip locked)
  returning d.storage_key;
$$;

create function public.finish_file_deletion(p_key text, p_error text)
returns void language plpgsql security definer set search_path = '' as $$
begin
  if p_error is null then
    delete from private.file_deletions where storage_key = p_key;
  else
    update private.file_deletions set last_error = left(p_error, 500) where storage_key = p_key;
  end if;
end;
$$;

-- ---------------------------------------------------------------------------
-- Who can call what
-- ---------------------------------------------------------------------------
revoke all on all functions in schema public from public, anon, authenticated;
revoke all on all functions in schema private from public, anon;
grant execute on function
  public.confirm_adult(text), public.my_account(), public.sync_match(jsonb),
  public.create_invite(uuid, uuid), public.join_match(text)
  to authenticated;
grant execute on function
  public.reserve_upload(uuid, uuid, uuid, text, text, bigint), public.complete_upload(uuid, uuid),
  public.resolve_clip(uuid, uuid),
  public.create_share_link(uuid, uuid, text, boolean), public.revoke_share(uuid, uuid),
  public.resolve_share(text), public.record_report(text, uuid, uuid, text, text),
  public.prepare_account_deletion(uuid), public.expire_old_rows(),
  public.take_file_deletions(integer), public.finish_file_deletion(text, text)
  to service_role;
