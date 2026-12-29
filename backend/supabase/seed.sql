-- Made-up data for local use only. Loaded by `supabase db reset`, never sent to a hosted project.
-- Sign in as alex@example.com, priya@example.com or sam@example.com with password: rallytally-local
insert into auth.users
  (instance_id, id, aud, role, email, encrypted_password, email_confirmed_at, created_at, updated_at,
   raw_app_meta_data, raw_user_meta_data, confirmation_token, recovery_token, email_change, email_change_token_new)
select '00000000-0000-0000-0000-000000000000', id::uuid, 'authenticated', 'authenticated', email,
       extensions.crypt('rallytally-local', extensions.gen_salt('bf')), now(), now(), now(),
       '{"provider":"email","providers":["email"]}', '{}', '', '', '', ''
from (values
  ('aaaaaaaa-0000-4000-8000-000000000001', 'alex@example.com'),
  ('aaaaaaaa-0000-4000-8000-000000000002', 'priya@example.com'),
  ('aaaaaaaa-0000-4000-8000-000000000003', 'sam@example.com')) as people (id, email);

insert into auth.identities (provider_id, user_id, identity_data, provider, created_at, updated_at)
select id::text, id, jsonb_build_object('sub', id, 'email', email), 'email', now(), now()
from auth.users where id::text like 'aaaaaaaa-0000-4000-8000-%';

update public.profiles set adult_confirmed_at = now(), playing_hand = 'right',
  display_name = case right(id::text, 1) when '1' then 'Alex' when '2' then 'Priya' else 'Sam' end
where id::text like 'aaaaaaaa-0000-4000-8000-%';

-- Alex hosts one tennis match (Priya has joined) and one soccer match (guests only).
do $$
declare
  v_invite jsonb;
begin
  perform set_config('request.jwt.claims', '{"sub":"aaaaaaaa-0000-4000-8000-000000000001","role":"authenticated"}', true);
  perform public.sync_match('{
    "id": "bbbbbbbb-0000-4000-8000-000000000001", "revision": 1, "sport": "tennis", "format": "singles",
    "started_at": "2026-12-20T16:00:00Z", "ended_at": "2026-12-20T17:25:00Z", "venue_name": "Indoor Court 2",
    "score": {"sets": [[6, 4], [3, 6], [7, 5]]},
    "players": [
      {"id": "cccccccc-0000-4000-8000-000000000001", "name": "Alex", "side": 1, "is_me": true},
      {"id": "cccccccc-0000-4000-8000-000000000002", "name": "Priya", "side": 2}],
    "stats": [
      {"player_id": "cccccccc-0000-4000-8000-000000000001", "stats": {"shots": 312, "forehand": 170, "backhand": 104, "serve": 38}},
      {"player_id": "cccccccc-0000-4000-8000-000000000002", "stats": {"shots": 305, "forehand": 141, "backhand": 127, "serve": 37}}],
    "highlights": [
      {"id": "dddddddd-0000-4000-8000-000000000001", "player_id": "cccccccc-0000-4000-8000-000000000002", "kind": "rally",
       "title": "24-shot rally", "at_ms": 1830000, "angles": [{"phone": 1}, {"phone": 2}]}]}');
  perform public.sync_match('{
    "id": "bbbbbbbb-0000-4000-8000-000000000002", "revision": 1, "sport": "soccer", "format": "5v5",
    "started_at": "2026-12-22T19:00:00Z", "ended_at": "2026-12-22T19:50:00Z", "surface_length_m": 40, "surface_width_m": 20,
    "score": {"goals": [2, 1]},
    "players": [
      {"id": "cccccccc-0000-4000-8000-000000000011", "name": "Alex", "side": 1, "is_me": true},
      {"id": "cccccccc-0000-4000-8000-000000000012", "name": "Jordan", "side": 1},
      {"id": "cccccccc-0000-4000-8000-000000000013", "name": "Riley", "side": 2}],
    "highlights": [
      {"id": "dddddddd-0000-4000-8000-000000000011", "player_id": "cccccccc-0000-4000-8000-000000000012", "kind": "goal",
       "title": "Jordan makes it 2-1", "at_ms": 2040000, "angles": [{"phone": 1}, {"phone": 3}, {"phone": 2}]}]}');
  v_invite := public.create_invite('bbbbbbbb-0000-4000-8000-000000000001', 'cccccccc-0000-4000-8000-000000000002');
  perform set_config('request.jwt.claims', '{"sub":"aaaaaaaa-0000-4000-8000-000000000002","role":"authenticated"}', true);
  perform public.join_match(v_invite ->> 'token');
end;
$$;
