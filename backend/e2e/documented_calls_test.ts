import { assert, assertEquals } from "@std/assert";
import { newMatch, Person } from "./_local.ts";

// Calls described in docs/backend-api.md that no other test makes over HTTP.
Deno.test("the documented reads and small writes work", async () => {
  const [host, friend] = await Promise.all([Person.signUp("Alex"), Person.signUp("Priya")]);
  const match = newMatch();
  const packed = new Blob(['{"points":[]}']).stream().pipeThrough(new CompressionStream("gzip"));
  const gzip = new Uint8Array(await new Response(packed).arrayBuffer());
  const details = { format_version: 1, gzip_base64: btoa(String.fromCharCode(...gzip)) };
  assertEquals((await host.rpc("sync_match", { p_match: { ...match.json, details } })).body.status, "saved");
  const invite = await host.rpc("create_invite", { p_match: match.id, p_player: match.guest });
  await friend.rpc("join_match", { p_token: invite.body.token });

  const list = await friend.rest("matches?select=*,match_players(*)&order=started_at.desc");
  assertEquals(list.body[0].match_players.length, 2);
  const stored = await friend.rest(`match_details?match_id=eq.${match.id}`);
  assertEquals(stored.body[0].payload_gzip, "\\x" + Array.from(gzip, (b) => b.toString(16).padStart(2, "0")).join(""));
  assertEquals((await friend.rest(`clips?match_id=eq.${match.id}`)).status, 403, "select=* is refused on clips");

  const fix = { match_id: match.id, player_id: match.me, field: "forehand", old_value: 12, new_value: 14, note: "x" };
  assertEquals((await friend.rest("corrections", "POST", fix)).status, 201);
  const [correction] = (await host.rest(`corrections?match_id=eq.${match.id}`)).body;
  assertEquals((await host.rest(`corrections?id=eq.${correction.id}`, "PATCH", { status: "accepted" })).status, 204);
  assertEquals((await friend.rest(`corrections?id=eq.${correction.id}`)).body[0].status, "accepted");

  assertEquals((await host.rest("consents", "POST", { kind: "filming", version: "1", granted: true })).status, 201);
  assertEquals((await host.rest("blocks", "POST", { blocked_id: friend.id })).status, 201);
  assertEquals((await friend.rest(`profiles?id=eq.${host.id}&select=display_name`)).body, []);
  assertEquals((await host.rest(`blocks?blocked_id=eq.${friend.id}`, "DELETE")).status, 204);
  assertEquals((await friend.rest(`profiles?id=eq.${host.id}&select=display_name`)).body, [{ display_name: "Alex" }]);

  const account = (await host.rpc("my_account", {})).body;
  assertEquals([account.display_name, account.adult_confirmed, account.shares_allowed], ["Alex", true, 20]);

  // The host may only be filming
  const filming = newMatch();
  filming.json.players[0].is_me = false;
  assertEquals((await host.rpc("sync_match", { p_match: filming.json })).body.status, "saved");
  assertEquals((await host.rest(`matches?id=eq.${filming.id}&select=id`)).body.length, 1);

  // Bad values are the caller's mistake, not a server error
  for (const bad of [{ id: "nope" }, { sport: "golf" }, { details: { format_version: 1, gzip_base64: "%%%" } }]) {
    const { status } = await host.rpc("sync_match", { p_match: { ...newMatch().json, ...bad } });
    assert(status >= 400 && status < 500, `${JSON.stringify(bad)} gave ${status}`);
  }
});
