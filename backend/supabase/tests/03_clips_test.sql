-- Upload limits, sharing, removal, expiry and account deletion.
begin;
\ir _helpers.psql
select no_plan();

create temp table w as select
  test.make_user('Host') as host, test.make_user('Priya') as player, test.make_user('Stranger') as stranger,
  '10000000-0000-4000-8000-000000000001'::uuid as m, '10000000-0000-4000-8000-000000000002'::uuid as solo,
  '00000000-0000-4000-8000-0000000000b1'::uuid as h;
select test.sync(host, test.match_json(m)), test.sync(host, test.match_json(solo)), test.seat(m, player) from w;

create function test.reserve(p_user uuid, p_match uuid, p_purpose text default 'share', p_size bigint default 1000, p_highlight uuid default '00000000-0000-4000-8000-0000000000b1')
returns text language sql as $$
  select test.server(format('select coalesce(r ->> ''clip_id'', r::text) from reserve_upload(%L, %L, %L, %L, ''video/mp4'', %s) r', p_user, p_match, p_highlight, p_purpose, p_size))
$$;

-- Reserving
select is(test.reserve(stranger, m), 'match_not_found', 'strangers cannot upload, or learn the match exists') from w;
select is(test.reserve(host, m, 'share', 1000, gen_random_uuid()), 'highlight_not_found', 'the highlight must exist') from w;
select is(test.reserve(host, m, 'share', 104857601), 'file_too_large', 'over 100 MB is refused') from w;
select is(test.reserve(host, m, 'training'), 'invalid_upload', 'only share and relay exist') from w;
create temp table c as select test.reserve(host, m)::uuid as id from w;
select matches((select storage_key from clips where id = c.id), '^clips/[0-9a-f-]{36}\.mp4$', 'file names hold no user or match id') from c;

-- Finishing
select is(test.server(format('select complete_upload(%L, %L)', player, c.id)), 'clip_not_found', 'only the uploader can finish') from w, c;
select is(test.server(format('select create_share_link(%L, %L, ''aa'', false)', host, c.id)), 'clip_not_found', 'an unfinished clip cannot be shared') from w, c;
select is(test.server(format('select complete_upload(%L, %L) ->> ''status''', host, c.id)), 'ready', 'finish') from w, c;
select is(test.server(format('select complete_upload(%L, %L) ->> ''status''', host, c.id)), 'ready', 'finishing twice is fine') from w, c;
select is((select expires_at from clips where id = c.id), now() + interval '90 days', 'shared clips last 90 days') from c;

-- Sharing
select is(test.server(format('select create_share_link(%L, %L, ''aa'', false)', player, c.id)), 'clip_not_found', 'only the owner shares') from w, c;
select isnt(test.server(format('select create_share_link(%L, %L, ''aa'', false) ->> ''link_id''', host, c.id)), null, 'share without names') from w, c;
select isnt(test.server(format('select create_share_link(%L, %L, ''bb'', true) ->> ''link_id''', host, c.id)), null, 'share with names') from w, c;
select is(test.server('select resolve_share(''aa'') ->> ''title'''), 'Backhand winner', 'the link opens');
select is(test.server('select resolve_share(''aa'') ->> ''players'''), '[]', 'names are hidden by default');
select is(test.server('select jsonb_array_length(resolve_share(''bb'') -> ''players'')'), '2', 'and shown when chosen');
select is(test.server('select resolve_share(''cc'')'), 'link_not_valid', 'an unknown link fails');
update share_links set expires_at = now() where token_hash = '\xbb';
select is(test.server('select resolve_share(''bb'')'), 'link_not_valid', 'an expired link fails');
update private.limits set active_links_per_clip = 2;
select is(test.server(format('select create_share_link(%L, %L, ''dd'', false)', host, c.id)), 'too_many_links', 'links per clip are limited') from w, c;

-- Fetching inside the match
select is(test.server(format('select resolve_clip(%L, %L) ->> ''size_bytes''', player, c.id)), '1000', 'players can fetch clips') from w, c;
select is(test.server(format('select resolve_clip(%L, %L)', stranger, c.id)), 'clip_not_found', 'strangers cannot') from w, c;

-- Reports
select is(test.server('select record_report(''aa'', null, null, ''child'', ''please check'')'), '', 'report from a link');
select is(test.server(format('select record_report(null, %L, %L, ''other'', null)', stranger, c.id)), 'clip_not_found', 'strangers need the link') from w, c;
select is((select count(*)::int from reports r, c where r.clip_id = c.id), 1, 'one report recorded');
select is(test.server('select resolve_share(''aa'') ->> ''title'''), 'Backhand winner', 'a report alone does not take the clip down');

-- The owner turns links off
select is(test.server(format('select revoke_share(%L, %L) ->> ''result''', stranger, c.id)), 'clip_not_found', 'strangers cannot revoke') from w, c;
select is(test.server(format('select revoke_share(%L, %L) ->> ''result''', host, c.id)), 'links_revoked', 'the owner turns links off') from w, c;
select is(test.server('select resolve_share(''aa'')'), 'link_not_valid', 'the link is dead at once');
select is((select count(*)::int from clips where id = c.id), 1, 'the clip is kept') from c;

-- Another player has it removed
select isnt(test.server(format('select create_share_link(%L, %L, ''ee'', false) ->> ''link_id''', host, c.id)), null, 'shared again') from w, c;
create temp table key1 as select storage_key as k from clips, c where clips.id = c.id;
select is(test.server(format('select revoke_share(%L, %L) ->> ''result''', player, c.id)), 'clip_removed', 'a player has it removed') from w, c;
select is(test.server('select resolve_share(''ee'')'), 'link_not_valid', 'the link is dead at once');
select is((select count(*)::int from private.file_deletions, key1 where storage_key = k and not_before <= now()), 1, 'the video is queued for deletion');
select is(test.reserve(host, m), 'removed_by_participant', 'and cannot be uploaded again') from w;

-- Limits
update private.limits set shares_per_30_days = 2, relays_per_30_days = 1;
select matches(test.reserve(host, solo), '^[0-9a-f-]{36}$', 'share 1 of 2') from w;
select matches(test.reserve(host, solo), '^[0-9a-f-]{36}$', 'share 2 of 2') from w;
select is(test.reserve(host, solo), 'upload_limit_reached', 'share 3 is refused') from w;
select matches(test.reserve(host, solo, 'relay'), '^[0-9a-f-]{36}$', 'relays are counted separately') from w;
select is(test.reserve(host, solo, 'relay'), 'upload_limit_reached', 'and also limited') from w;

-- Expiry
update clips set expires_at = now() - interval '1 second' where id = (select id from clips, w where owner_id = host order by clips.id limit 1);
create temp table before as select count(*)::int as n from clips, w where owner_id = host;
select isnt(test.server('select expire_old_rows()'), null, 'nightly expiry runs');
select is((select count(*)::int from clips, w where owner_id = host), (select n - 1 from before), 'only the expired clip goes');

-- The deletion queue
insert into private.file_deletions (storage_key, not_before) values ('t/now', '-infinity'), ('t/later', now() + interval '10 minutes');
create temp table taken as select test.server('select array_agg(k)::text from take_file_deletions(500) k') as keys;
select ok(keys like '%t/now%' and keys not like '%t/later%', 'only files that are due are handed out') from taken;
select ok(coalesce(test.server('select array_agg(k)::text from take_file_deletions(500) k'), '') not like '%t/now%', 'a file is not handed out twice');
select test.server('select finish_file_deletion(''t/now'', ''storage down'')');
select is((select last_error from private.file_deletions where storage_key = 't/now'), 'storage down', 'a failure stays queued');
select test.server('select finish_file_deletion(''t/now'', null)');
select is((select count(*)::int from private.file_deletions where storage_key = 't/now'), 0, 'success clears it');

-- Deleting an account
create temp table keys as select storage_key as k, created_at from clips, w where owner_id = host;
select ok((select count(*) from keys) > 0, 'setup: the host still has clips');
select test.server(format('select prepare_account_deletion(%L)', host)) from w;
select test.server(format('select prepare_account_deletion(%L)', host)) from w;
delete from auth.users where id = (select host from w);
select is((select count(*)::int from profiles, w where id = host), 0, 'the profile is gone');
select is((select count(*)::int from matches, w where id = solo), 0, 'a match nobody else joined is gone');
select is((select count(*)::int from matches, w where id = m and host_id is null), 1, 'a shared match stays, without a host');
select is((select display_name from match_players, w where match_id = m and id = '00000000-0000-4000-8000-0000000000a1'), 'Deleted player', 'their name is gone');
select is((select display_name from match_players, w where match_id = m and user_id = player), 'Priya', 'the other player is untouched');
select is(test.try(player, format('select id from match_stats where match_id = %L', m)) like '%does not exist%', true, 'sanity: bad column is an error, not an empty result') from w;
select is(test.try(player, format('select stats from match_stats where match_id = %L', m)), '1 rows', 'and can still read the match') from w;
select is((select count(*)::int from keys join private.file_deletions on storage_key = k), (select count(*)::int from keys), 'every one of their videos is queued');
select ok((select bool_and(not_before >= created_at + interval '15 minutes') from keys join private.file_deletions on storage_key = k), 'unfinished uploads wait until their link has died');

-- The reverse: a player leaves by deleting, and the host's next sync must not bring the name back
create temp table w2 as select test.make_user('Host2') as host, test.make_user('Gone') as player, '10000000-0000-4000-8000-000000000003'::uuid as m;
select test.sync(host, test.match_json(m)), test.seat(m, player) from w2;
select test.server(format('select prepare_account_deletion(%L)', player)) from w2;
delete from auth.users where id = (select player from w2);
select is(test.sync(host, test.match_json(m, 2)), '1 rows', 'the host syncs with the old name') from w2;
select is((select display_name from match_players, w2 where match_id = m and id = '00000000-0000-4000-8000-0000000000a2'), 'Deleted player', 'the name stays deleted');
select is(test.run(host, format('select create_invite(%L, ''00000000-0000-4000-8000-0000000000a2'')', m)), 'spot_taken', 'and the spot cannot be given away') from w2;

select * from finish();
rollback;
