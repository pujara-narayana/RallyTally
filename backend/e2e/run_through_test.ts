import { assert, assertEquals } from "@std/assert";
import { callPublic, files, newMatch, Person, SHARE_PAGE_KEY, upload } from "./_local.ts";

const open = (url: string) =>
  callPublic("open-share", { token: url.split("/").pop() }, { "x-share-page-key": SHARE_PAGE_KEY });
const bytesAt = async (url: string) => new Uint8Array(await (await fetch(url)).arrayBuffer());

Deno.test("two players: sync, join, upload, share, open, revoke, remove, delete account", async () => {
  const [host, friend] = await Promise.all([Person.signUp("Alex"), Person.signUp("Priya")]);
  const match = newMatch();

  assertEquals((await host.rpc("sync_match", { p_match: match.json })).body, { status: "saved", revision: 1 });
  assertEquals((await friend.rest(`matches?id=eq.${match.id}`)).body, [], "not visible before joining");
  const invite = await host.rpc("create_invite", { p_match: match.id, p_player: match.guest });
  assertEquals((await friend.rpc("join_match", { p_token: invite.body.token })).body, {
    match_id: match.id,
    player_id: match.guest,
  });
  assertEquals((await friend.rest(`matches?id=eq.${match.id}&select=score`)).body, [{ score: { sets: [[6, 4]] } }]);

  // A relayed angle goes from one phone to another
  const angle = await upload(friend, match, "relay");
  const fetched = await host.call("download-clip", { clip_id: angle.id });
  assertEquals(await bytesAt(fetched.body.video_url), angle.bytes);

  // A finished highlight goes to a public link
  const clip = await upload(host, match);
  const share = await host.call("create-share", { clip_id: clip.id });
  const opened = await open(share.body.url);
  assertEquals([opened.status, opened.body.title, opened.body.players], [200, "Backhand winner", []]);
  assertEquals(await bytesAt(opened.body.video_url), clip.bytes, "a viewer gets the exact video");
  const text = JSON.stringify(opened.body).replace(opened.body.video_url, "");
  for (const secret of [match.id, host.id, friend.id, "Alex", "Priya", "storage_key"]) {
    assert(!text.includes(secret), `leaked ${secret}`);
  }
  const named = await host.call("create-share", { clip_id: clip.id, show_names: true });
  assertEquals((await open(named.body.url)).body.players, [{ name: "Alex", side: 1 }, { name: "Priya", side: 2 }]);

  // The owner turns the links off, then shares again
  assertEquals((await host.call("revoke-share", { clip_id: clip.id })).body, { result: "links_revoked" });
  assertEquals((await open(share.body.url)).body, { error: "link_not_valid" });
  const again = await host.call("create-share", { clip_id: clip.id });
  const viewing = (await open(again.body.url)).body.video_url;

  // The other player has it removed: link, video and even an already opened page stop working
  assertEquals((await friend.call("revoke-share", { clip_id: clip.id })).body, { result: "clip_removed" });
  assertEquals((await open(again.body.url)).status, 404);
  assertEquals(await files.find(clip.key), null, "the video is gone from storage");
  const late = await fetch(viewing);
  await late.body?.cancel();
  assertEquals(late.status, 404, "a page that was already open cannot load it");

  // Deleting an account
  const second = newMatch();
  await friend.rpc("sync_match", { p_match: second.json });
  const own = await upload(friend, second);
  assertEquals((await friend.call("delete-account", {})).body, { error: "invalid_confirm" });
  assertEquals((await friend.call("delete-account", { confirm: "DELETE" })).body, { result: "account_deleted" });
  assertEquals(await files.find(own.key), null, "their video is gone");
  const names = await host.rest(`match_players?match_id=eq.${match.id}&select=display_name&order=side`);
  assertEquals(names.body, [{ display_name: "Alex" }, { display_name: "Deleted player" }]);
  assertEquals((await friend.call("create-share", { clip_id: own.id })).status, 401, "their old login no longer works");
  assertEquals((await friend.rest("matches")).body, [], "and shows nothing");
});
