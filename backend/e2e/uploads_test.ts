import { assertEquals } from "@std/assert";
import { files, newMatch, Person, put, sql, upload, video } from "./_local.ts";

async function setup() {
  const host = await Person.signUp("Host");
  const match = newMatch();
  await host.rpc("sync_match", { p_match: match.json });
  const reserve = (size: number) =>
    host.call("create-upload", {
      match_id: match.id,
      highlight_id: match.highlight,
      purpose: "share",
      content_type: "video/mp4",
      size_bytes: size,
    });
  return { host, match, reserve };
}

Deno.test("an upload link only accepts the promised file", async () => {
  const { host, reserve } = await setup();
  const { body } = await reserve(5000);
  assertEquals((await host.call("finish-upload", { clip_id: body.clip_id })).body, { error: "file_not_uploaded" });
  assertEquals(await put(body.upload_url, video(5001)), 403, "too big");
  assertEquals(await put(body.upload_url, video(4999)), 403, "too small");
  assertEquals(await put(body.upload_url, video(5000), "text/html"), 403, "wrong type");
  assertEquals(
    await put(body.upload_url.replace(body.clip_id, crypto.randomUUID()), video(5000)),
    403,
    "another file name",
  );
  assertEquals(
    await put(body.upload_url.replace("X-Amz-Expires=600", "X-Amz-Expires=9999"), video(5000)),
    403,
    "stretched expiry",
  );
  assertEquals(await put(body.upload_url, video(5000)), 200, "the right file");
  assertEquals((await host.call("finish-upload", { clip_id: body.clip_id })).body.status, "ready");
});

Deno.test("a wrong file is caught even if storage let it in", async () => {
  const { host, reserve } = await setup();
  const { body } = await reserve(5000);
  const key = await sql(`select storage_key from clips where id = '${body.clip_id}'`);
  assertEquals(await put(await files.uploadLink(key, "video/mp4", 9000), video(9000)), 200);
  assertEquals((await host.call("finish-upload", { clip_id: body.clip_id })).body, { error: "wrong_file" });
  assertEquals((await host.rest(`clips?id=eq.${body.clip_id}&select=id`)).body, []);
  assertEquals(
    await sql(`select count(*) from private.file_deletions where storage_key = '${key}'`),
    "1",
    "queued for deletion",
  );
});

Deno.test("25 uploads at the same moment cannot beat the limit of 20", async () => {
  const { host, reserve } = await setup();
  const results = await Promise.all(Array.from({ length: 25 }, () => reserve(1000)));
  assertEquals(results.filter((r) => r.status === 200).length, 20);
  assertEquals(results.filter((r) => r.body.error === "upload_limit_reached").length, 5);
  assertEquals((await host.rpc("my_account", {})).body.shares_used, 20);
});

Deno.test("deleting a clip or a match also deletes its video", async () => {
  const { host, match } = await setup();
  const [first, second] = [await upload(host, match), await upload(host, match)];
  // Tests share one queue, so another one may already have emptied it. Queued or gone are both right.
  const queuedOrGone = async (key: string) =>
    await sql(`select count(*) from private.file_deletions where storage_key = '${key}'`) === "1" ||
    await files.find(key) === null;
  assertEquals((await host.rest(`clips?id=eq.${first.id}`, "DELETE")).status, 204);
  assertEquals([await queuedOrGone(first.key), await queuedOrGone(second.key)], [true, false]);
  assertEquals((await host.rest(`matches?id=eq.${match.id}`, "DELETE")).status, 204);
  assertEquals(await queuedOrGone(second.key), true);
});
