-- Every table, tried by four people: signed out, a stranger, a player in the match, and the host.
begin;
\ir _helpers.psql
select no_plan();

create temp table who as select
  test.make_user('Host') as host, test.make_user('Player') as player, test.make_user('Stranger') as stranger,
  '10000000-0000-4000-8000-000000000001'::uuid as match;
select is(test.sync(host, test.match_json(match)), '1 rows', 'setup: match saved') from who;
select test.seat(match, player) from who;
insert into public.clips (id, match_id, highlight_id, owner_id, purpose, storage_key, content_type, size_bytes, status, expires_at)
  select '20000000-0000-4000-8000-000000000001', match, '00000000-0000-4000-8000-0000000000b1', host, 'share', 'clips/access-test', 'video/mp4', 10, 'ready', now() + interval '1 day' from who;
insert into public.share_links (clip_id, created_by, token_hash, expires_at)
  select '20000000-0000-4000-8000-000000000001', host, 'x', now() + interval '1 day' from who;
insert into public.corrections (match_id, user_id, field, new_value) select match, player, 'score', '1' from who;
insert into public.consents (user_id, kind, version, granted) select host, 'terms', '1', true from who;
insert into public.blocks (blocker_id, blocked_id) select host, test.make_user('Blocked') from who;
insert into public.reports (match_id, reason) select match, 'other' from who;
insert into public.match_invites (match_id, player_id, token_hash, expires_at)
  select match, '00000000-0000-4000-8000-0000000000a2', 'y', now() + interval '1 day' from who;

-- Expected results in order: signed out, stranger, player, host.
create temp table expected (name text, sql text, results text[]);
insert into expected values
  -- Reading. Rows are limited to this test's data.
  ('read matches',        'select id from matches where id = $match',                       '{denied,0 rows,1 rows,1 rows}'),
  ('read match_players',  'select id from match_players where match_id = $match',           '{denied,0 rows,2 rows,2 rows}'),
  ('read match_stats',    'select stats from match_stats where match_id = $match',          '{denied,0 rows,1 rows,1 rows}'),
  ('read match_details',  'select payload_gzip from match_details where match_id = $match', '{denied,0 rows,1 rows,1 rows}'),
  ('read highlights',     'select id from highlights where match_id = $match',              '{denied,0 rows,1 rows,1 rows}'),
  ('read clips',          'select id, status from clips where match_id = $match',           '{denied,0 rows,1 rows,1 rows}'),
  ('read clip location',  'select storage_key from clips where match_id = $match',          '{denied,denied,denied,denied}'),
  ('read share_links',    'select id from share_links',                                     '{denied,0 rows,1 rows,1 rows}'),
  ('read link hash',      'select token_hash from share_links',                             '{denied,denied,denied,denied}'),
  ('read corrections',    'select id from corrections where match_id = $match',             '{denied,0 rows,1 rows,1 rows}'),
  ('read host consents',  'select id from consents where user_id = $host',                  '{denied,0 rows,0 rows,1 rows}'),
  ('read host blocks',    'select blocked_id from blocks where blocker_id = $host',         '{denied,0 rows,0 rows,1 rows}'),
  ('read host profile',   'select display_name from profiles where id = $host',             '{denied,0 rows,1 rows,1 rows}'),
  ('read age answer',     'select adult_confirmed_at from profiles where id = $host',       '{denied,denied,denied,denied}'),
  ('read match_invites',  'select id from match_invites',                                   '{denied,denied,denied,denied}'),
  ('read reports',        'select id from reports',                                         '{denied,denied,denied,denied}'),
  ('read private limits', 'select * from private.limits',                                   '{denied,denied,denied,denied}'),
  ('read deletion queue', 'select * from private.file_deletions',                           '{denied,denied,denied,denied}'),
  -- Changing the match. The host too must go through sync_match().
  ('add match',           'insert into matches (id, host_id, sport, format, started_at, revision) values (gen_random_uuid(), auth.uid(), ''tennis'', ''singles'', now(), 1)', '{denied,denied,denied,denied}'),
  ('edit match',          'update matches set revision = 99 where id = $match',             '{denied,denied,denied,denied}'),
  ('delete match',        'delete from matches where id = $match',                          '{denied,0 rows,0 rows,1 rows}'),
  ('add player',          'insert into match_players (match_id, id, display_name, side) values ($match, gen_random_uuid(), ''X'', 1)', '{denied,denied,denied,denied}'),
  ('take over a spot',    'update match_players set user_id = auth.uid() where match_id = $match', '{denied,denied,denied,denied}'),
  ('delete players',      'delete from match_players where match_id = $match',              '{denied,denied,denied,denied}'),
  ('add stats',           'insert into match_stats values ($match, ''00000000-0000-4000-8000-0000000000a2'', ''{}'')', '{denied,denied,denied,denied}'),
  ('edit stats',          'update match_stats set stats = ''{}'' where match_id = $match',  '{denied,denied,denied,denied}'),
  ('delete stats',        'delete from match_stats where match_id = $match',                '{denied,denied,denied,denied}'),
  ('add details',         'insert into match_details (match_id, format_version, payload_gzip) values ($match, 1, ''x'')', '{denied,denied,denied,denied}'),
  ('edit details',        'update match_details set format_version = 2 where match_id = $match', '{denied,denied,denied,denied}'),
  ('delete details',      'delete from match_details where match_id = $match',              '{denied,denied,denied,denied}'),
  ('add highlight',       'insert into highlights (match_id, id, kind, title, at_ms) values ($match, gen_random_uuid(), ''goal'', ''X'', 1)', '{denied,denied,denied,denied}'),
  ('unblock highlight',   'update highlights set sharing_blocked_at = null where match_id = $match', '{denied,denied,denied,denied}'),
  ('delete highlight',    'delete from highlights where match_id = $match',                 '{denied,denied,denied,denied}'),
  -- Clips and links
  ('add clip',            'insert into clips (match_id, owner_id, purpose, storage_key, content_type, size_bytes, expires_at) values ($match, auth.uid(), ''share'', ''k'', ''video/mp4'', 1, now())', '{denied,denied,denied,denied}'),
  ('edit clip',           'update clips set expires_at = now() + interval ''9 years''',     '{denied,denied,denied,denied}'),
  ('delete clip',         'delete from clips where match_id = $match',                      '{denied,0 rows,0 rows,1 rows}'),
  ('add link',            'insert into share_links (clip_id, created_by, token_hash, expires_at) values (gen_random_uuid(), auth.uid(), ''z'', now())', '{denied,denied,denied,denied}'),
  ('un-revoke link',      'update share_links set revoked_at = null',                       '{denied,denied,denied,denied}'),
  ('delete link',         'delete from share_links',                                        '{denied,denied,denied,denied}'),
  -- Corrections
  ('add correction',      'insert into corrections (match_id, field, new_value) values ($match, ''score'', ''2'')', '{denied,denied,1 rows,1 rows}'),
  ('pose as someone',     'insert into corrections (match_id, user_id, field, new_value) values ($match, $host, ''score'', ''2'')', '{denied,denied,denied,denied}'),
  ('decide correction',   'update corrections set status = ''accepted'' where match_id = $match', '{denied,0 rows,0 rows,1 rows}'),
  ('rewrite correction',  'update corrections set new_value = ''9'' where match_id = $match', '{denied,denied,denied,denied}'),
  ('delete correction',   'delete from corrections where match_id = $match',                '{denied,denied,denied,denied}'),
  -- Your own account
  ('rename the host',     'update profiles set display_name = ''X'' where id = $host',      '{denied,0 rows,0 rows,1 rows}'),
  ('fake the age answer', 'update profiles set adult_confirmed_at = now()',                 '{denied,denied,denied,denied}'),
  ('add profile',         'insert into profiles (id) values (gen_random_uuid())',           '{denied,denied,denied,denied}'),
  ('delete profile',      'delete from profiles where id = $host',                          '{denied,denied,denied,denied}'),
  ('add own consent',     'insert into consents (kind, version, granted) values (''terms'', ''1'', true)', '{denied,1 rows,1 rows,1 rows}'),
  ('consent to adult',    'insert into consents (kind, version, granted) values (''adult'', ''1'', true)', '{denied,denied,denied,denied}'),
  ('edit consent',        'update consents set granted = false',                            '{denied,denied,denied,denied}'),
  ('delete consent',      'delete from consents',                                           '{denied,denied,denied,denied}'),
  ('remove host block',   'delete from blocks where blocker_id = $host',                    '{denied,0 rows,0 rows,1 rows}'),
  ('block as the host',   'insert into blocks (blocker_id, blocked_id) values ($host, $stranger)', '{denied,denied,denied,denied}'),
  ('edit block',          'update blocks set created_at = now()',                           '{denied,denied,denied,denied}'),
  -- Server-only tables and functions
  ('add invite row',      'insert into match_invites (match_id, player_id, token_hash, expires_at) values ($match, $match, ''q'', now())', '{denied,denied,denied,denied}'),
  ('add report row',      'insert into reports (reason) values (''other'')',                '{denied,denied,denied,denied}'),
  ('raise own limits',    'update private.limits set shares_per_30_days = 999',             '{denied,denied,denied,denied}'),
  ('call reserve_upload', 'select reserve_upload($host, $match, $match, ''share'', ''video/mp4'', 1)', '{denied,denied,denied,denied}'),
  ('call complete_upload','select complete_upload($host, $match)',                          '{denied,denied,denied,denied}'),
  ('call resolve_clip',   'select resolve_clip($host, $match)',                             '{denied,denied,denied,denied}'),
  ('call create_share_link', 'select create_share_link($host, $match, ''aa'', true)',       '{denied,denied,denied,denied}'),
  ('call revoke_share',   'select revoke_share($host, $match)',                             '{denied,denied,denied,denied}'),
  ('call resolve_share',  'select resolve_share(''aa'')',                                   '{denied,denied,denied,denied}'),
  ('call record_report',  'select record_report(null, $host, $match, ''other'', null)',     '{denied,denied,denied,denied}'),
  ('call prepare_account_deletion', 'select prepare_account_deletion($host)',               '{denied,denied,denied,denied}'),
  ('call expire_old_rows','select expire_old_rows()',                                       '{denied,denied,denied,denied}'),
  ('call take_file_deletions', 'select take_file_deletions(1)',                             '{denied,denied,denied,denied}'),
  ('call finish_file_deletion', 'select finish_file_deletion(''k'', null)',                 '{denied,denied,denied,denied}'),
  ('call nightly job',    'select private.call_nightly_cleanup()',                          '{denied,denied,denied,denied}');

select is(
         test.try(p.id, replace(replace(replace(e.sql, '$match', quote_literal(w.match) || '::uuid'), '$host', quote_literal(w.host) || '::uuid'), '$stranger', quote_literal(w.stranger) || '::uuid')),
         e.results[p.n], format('%s: %s', p.label, e.name))
  from expected e cross join who w
  cross join lateral (values (1, 'signed out', null::uuid), (2, 'stranger', w.stranger), (3, 'player', w.player), (4, 'host', w.host)) p (n, label, id)
 order by e.name, p.n;

-- The matrix must not fall behind: every table has row-level security, and none is missing above.
select is_empty($$
  select c.relname from pg_class c where c.relkind = 'r' and not c.relrowsecurity and c.relnamespace in ('public'::regnamespace, 'private'::regnamespace)
$$, 'every table has row-level security on');
select is_empty($$
  select c.relname::text from pg_class c where c.relkind = 'r' and c.relnamespace in ('public'::regnamespace, 'private'::regnamespace)
  and not exists (select 1 from expected e where e.sql ~ ('^select .* from (private\.)?' || c.relname || '\M'))
$$, 'every table is read-tested above');
select is_empty($$
  select p.proname::text from pg_proc p where p.pronamespace = 'public'::regnamespace
  and (has_function_privilege('anon', p.oid, 'execute')
       or (has_function_privilege('authenticated', p.oid, 'execute') and p.proname not in ('confirm_adult', 'my_account', 'sync_match', 'create_invite', 'join_match')))
$$, 'only the five app functions can be called by users, and none by signed-out people');
select is_empty($$
  select p.proname::text from pg_proc p where p.pronamespace in ('public'::regnamespace, 'private'::regnamespace)
  and p.prosecdef and not coalesce(p.proconfig::text like '%search_path=%', false)
$$, 'every elevated function has a fixed search path');

-- Blocking hides profiles both ways, even inside a shared match.
insert into public.blocks (blocker_id, blocked_id) select player, host from who;
select is(test.try(host, format('select id from profiles where id = %L', player)), '0 rows', 'a blocked host cannot see the player''s profile') from who;
select is(test.try(player, format('select id from profiles where id = %L', host)), '0 rows', 'the player who blocked no longer sees the host') from who;

select * from finish();
rollback;
