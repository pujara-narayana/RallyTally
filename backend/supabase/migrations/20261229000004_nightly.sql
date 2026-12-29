-- Nightly cleanup. The database cannot reach R2 itself, so it calls the nightly-cleanup function.
--
-- Two values must be added to Vault once per environment (see docs/backend-api.md, "Going live"):
--   project_url  e.g. https://<project>.supabase.co
--   cron_key     the same value as the CRON_KEY function secret
-- Until both exist the job does nothing.

create extension if not exists pg_cron;
create extension if not exists pg_net;

create function private.call_nightly_cleanup()
returns bigint language plpgsql security definer set search_path = '' as $$
declare
  v_url text;
  v_key text;
begin
  select decrypted_secret into v_url from vault.decrypted_secrets where name = 'project_url';
  select decrypted_secret into v_key from vault.decrypted_secrets where name = 'cron_key';
  if v_url is null or v_key is null then
    raise warning 'nightly cleanup skipped: project_url or cron_key is missing from Vault';
    return null;
  end if;
  return net.http_post(
    url := v_url || '/functions/v1/nightly-cleanup',
    headers := jsonb_build_object('content-type', 'application/json', 'x-cron-key', v_key),
    body := '{}'::jsonb,
    timeout_milliseconds := 60000);
end;
$$;
revoke all on function private.call_nightly_cleanup() from public, anon, authenticated;

select cron.schedule('nightly-cleanup', '17 9 * * *', 'select private.call_nightly_cleanup()');
