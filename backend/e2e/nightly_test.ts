import { assertEquals } from "@std/assert";
import { CRON_KEY, files, newMatch, Person, sql, upload } from "./_local.ts";

// Starts the job the way the real schedule does: database, then Vault settings, then the function.
Deno.test("the scheduled job removes expired videos and nothing else", async () => {
  const host = await Person.signUp("Host");
  const match = newMatch();
  await host.rpc("sync_match", { p_match: match.json });
  const [old, fresh] = [await upload(host, match), await upload(host, match)];
  await sql(`update clips set expires_at = now() - interval '1 second' where id = '${old.id}'`);

  assertEquals(await sql("select schedule from cron.job where jobname = 'nightly-cleanup'"), "17 9 * * *");
  await sql(`delete from vault.secrets where name in ('project_url', 'cron_key');
             select vault.create_secret('http://supabase_kong_rallytally:8000', 'project_url');
             select vault.create_secret('${CRON_KEY}', 'cron_key');`);
  try {
    const request = await sql("select private.call_nightly_cleanup()");
    let reply = "";
    for (let i = 0; i < 100 && !reply; i++) {
      await new Promise((done) => setTimeout(done, 200));
      reply = await sql(`select status_code || ' ' || content from net._http_response where id = ${request}`);
    }
    assertEquals(reply.slice(0, 4), "200 ", reply);
  } finally {
    await sql("delete from vault.secrets where name in ('project_url', 'cron_key')");
  }
  assertEquals(await files.find(old.key), null, "the expired video is gone");
  assertEquals((await files.find(fresh.key))?.size, fresh.bytes.length, "the current one is untouched");
});
