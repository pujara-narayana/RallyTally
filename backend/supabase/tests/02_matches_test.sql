-- sync_match(), invites and joining.
begin;
\ir _helpers.psql
select no_plan();

create temp table w as select
  test.make_user('Host') as host, test.make_user('Priya') as player, test.make_user('Stranger') as stranger,
  test.make_user('Young', false) as unconfirmed, '10000000-0000-4000-8000-000000000001'::uuid as m,
  '00000000-0000-4000-8000-0000000000a1'::uuid as a1, '00000000-0000-4000-8000-0000000000a2'::uuid as a2;

create function test.call(p_user uuid, p_match jsonb) returns text language plpgsql as $$
declare v text;
begin
  begin
    perform set_config('request.jwt.claims', json_build_object('sub', p_user)::text, true);
    v := public.sync_match(p_match) ->> 'status';
  exception when others then v := sqlerrm;
  end;
  return v;
end $$;

-- Age
select is(test.call(unconfirmed, test.match_json(m)), 'age_not_confirmed', 'no match before confirming age') from w;
select is(test.run(unconfirmed, 'select confirm_adult(''2027-01'')'), '1 rows', 'confirm age') from w;
select is((select count(*)::int from consents where user_id = unconfirmed and kind = 'adult'), 1, 'the answer is on record') from w;
select is(test.call(unconfirmed, test.match_json(gen_random_uuid())), 'saved', 'then matches can be saved') from w;
select is(test.try(null, 'select sync_match(''{}'')'), 'denied', 'signed-out people cannot sync');

-- Repeat-safe
select is(test.call(host, test.match_json(m, 2)), 'saved', 'first sync') from w;
select is(test.call(host, test.match_json(m, 2)), 'unchanged', 'repeating it changes nothing') from w;
select is(test.call(host, test.match_json(m, 1) || '{"venue_name":"Old"}'), 'stale', 'an older revision is refused') from w;
select is((select venue_name from matches where id = m), null, 'and did not overwrite anything') from w;
select is(test.call(host, test.match_json(m, 3) || '{"venue_name":"Court 4"}'), 'saved', 'a newer revision is saved') from w;
select is((select venue_name || revision from matches where id = m), 'Court 43', 'with its new values') from w;
select is((select count(*)::int from match_players where match_id = m), 2, 'no duplicate players') from w;
select is((select user_id from match_players where match_id = m and id = a1), host, 'is_me links the host') from w;
select is((select display_name from match_players where match_id = m and id = a1), 'Host', 'under their profile name') from w;

-- All or nothing
select is(test.call(host, jsonb_set(test.match_json(m, 4) || '{"venue_name":"Broken"}', '{stats,0,player_id}', '"00000000-0000-4000-8000-0000000000ff"'))
          like '%foreign key%', true, 'stats for an unknown player fail') from w;
select is((select venue_name || revision from matches where id = m), 'Court 43', 'and nothing from that sync is kept') from w;

-- Not your match
select is(test.call(stranger, test.match_json(m, 9)), 'not_host', 'a stranger cannot overwrite a match') from w;

-- Bad input
select is(test.call(host, test.match_json(gen_random_uuid()) || '{"players":[]}'), 'wrong_player_count', 'no players') from w;
select is(test.call(host, test.match_json(gen_random_uuid()) || '{"revision":0}'), 'invalid_match', 'revision must start at 1') from w;
select is(test.call(host, '{}'), 'invalid_match', 'empty match') from w;
select is(test.call(host, test.match_json(gen_random_uuid()) || '{"format":"8v8"}') like '%check constraint%', true, 'tennis cannot be 8v8') from w;
select is(test.call(host, test.match_json(gen_random_uuid()) || '{"sport":"soccer","format":"8v8"}'), 'saved', 'soccer can') from w;
select is(test.call(host, test.match_json(gen_random_uuid()) || '{"sport":"soccer","format":"9v9"}') like '%check constraint%', true, 'but not 9v9') from w;
select is(test.call(host, jsonb_set(test.match_json(gen_random_uuid()), '{players,1,is_me}', 'true')), 'more_than_one_me', 'the host is one player') from w;

-- Invites
create function test.invite(p_user uuid, p_match uuid, p_player uuid) returns text language plpgsql as $$
begin
  perform set_config('request.jwt.claims', json_build_object('sub', p_user)::text, true);
  return public.create_invite(p_match, p_player) ->> 'token';
exception when others then return sqlerrm;
end $$;
create function test.join(p_user uuid, p_token text) returns text language plpgsql as $$
begin
  perform set_config('request.jwt.claims', json_build_object('sub', p_user)::text, true);
  return public.join_match(p_token) ->> 'player_id';
exception when others then return sqlerrm;
end $$;
select is(test.invite(stranger, m, a2), 'not_host', 'only the host invites') from w;
select is(test.invite(host, m, a1), 'spot_taken', 'not for a spot someone has') from w;
create temp table t1 as select test.invite(host, m, a2) as token from w;
select is((select count(*)::int from match_invites where token_hash = convert_to((select token from t1), 'utf8')), 0, 'the code itself is not stored');
create temp table t2 as select test.invite(host, m, a2) as token from w;
select matches((select token from t2), '^[A-Za-z0-9_-]{32}$', 'the code is safe in a link');
select is(test.join(player, (select token from t1)), 'invite_not_valid', 'a new invite replaces the old one') from w;
select is(test.join(host, (select token from t2)), 'already_in_match', 'the host cannot take a second spot') from w;
update match_invites set expires_at = now() - interval '1 second' where match_id = (select m from w);
select is(test.join(player, (select token from t2)), 'invite_not_valid', 'expired invites fail') from w;
update match_invites set expires_at = now() + interval '1 day' where match_id = (select m from w);
insert into blocks (blocker_id, blocked_id) select player, host from w;
select is(test.join(player, (select token from t2)), 'invite_not_valid', 'blocked people cannot join each other') from w;
delete from blocks;
select is(test.join(player, (select token from t2)), a2::text, 'joining works') from w;
select is(test.join(stranger, (select token from t2)), 'invite_not_valid', 'an invite works once') from w;
select is((select display_name from match_players where match_id = m and id = a2), 'Priya', 'the spot takes the player''s own name') from w;

-- A later sync respects the person who joined
select is(test.call(host, test.match_json(m, 5)), 'saved', 'the host syncs again') from w;
select is((select user_id::text || display_name from match_players where match_id = m and id = a2), player || 'Priya', 'the player stays, with their own name') from w;
select is(test.call(host, jsonb_set(jsonb_set(test.match_json(m, 6), '{players,0,is_me}', 'false'), '{players,1,is_me}', 'true')), 'spot_taken', 'the host cannot take their spot') from w;

-- Highlights: normal ones follow the host, removed ones stay blocked
update highlights set sharing_blocked_at = now() where match_id = (select m from w);
select is(test.call(host, test.match_json(m, 7) || '{"highlights":[]}'), 'saved', 'sync without the highlight') from w;
select is(test.call(host, test.match_json(m, 8)), 'saved', 'and with it again') from w;
select isnt((select sharing_blocked_at from highlights where match_id = m), null, 'the removal still counts') from w;

-- Daily limit
update private.limits set new_matches_per_day = 1;
select is(test.call(host, test.match_json(gen_random_uuid())), 'too_many_matches', 'new matches are limited') from w;
select is(test.call(host, test.match_json(m, 9)), 'saved', 'existing ones can still be updated') from w;

select * from finish();
rollback;
