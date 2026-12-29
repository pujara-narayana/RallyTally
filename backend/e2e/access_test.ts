import { assertEquals } from "@std/assert";
import { API, callPublic, newMatch, Person, upload } from "./_local.ts";

Deno.test("every function refuses callers without the right key or login", async () => {
  const id = crypto.randomUUID();
  for (
    const name of ["create-upload", "finish-upload", "download-clip", "create-share", "revoke-share", "delete-account"]
  ) {
    assertEquals((await callPublic(name, { clip_id: id, confirm: "DELETE" })).status, 401, `${name} without a login`);
    assertEquals(
      (await callPublic(name, { clip_id: id }, { authorization: "Bearer nonsense" })).status,
      401,
      `${name} with a fake login`,
    );
  }
  assertEquals((await callPublic("open-share", { token: "x" })).body, { error: "wrong_key" });
  assertEquals((await callPublic("open-share", { token: "x" }, { "x-share-page-key": "guess" })).body, {
    error: "wrong_key",
  });
  assertEquals((await callPublic("nightly-cleanup", {})).body, { error: "wrong_key" });
  assertEquals((await callPublic("report-clip", { clip_id: id, reason: "other" })).body, { error: "not_signed_in" });
});

Deno.test("signed-out people get nothing from the database", async () => {
  const response = await fetch(`${API}/rest/v1/matches`);
  await response.body?.cancel();
  assertEquals(response.status, 401);
});

Deno.test("a stranger cannot reach someone else's clip", async () => {
  const [host, stranger] = await Promise.all([Person.signUp("Host"), Person.signUp("Stranger")]);
  const match = newMatch();
  await host.rpc("sync_match", { p_match: match.json });
  const clip = await upload(host, match);
  const upload_ = {
    match_id: match.id,
    highlight_id: match.highlight,
    purpose: "share",
    content_type: "video/mp4",
    size_bytes: 10,
  };
  assertEquals((await stranger.call("create-upload", upload_)).body, { error: "match_not_found" });
  for (const name of ["finish-upload", "download-clip", "create-share", "revoke-share"]) {
    assertEquals((await stranger.call(name, { clip_id: clip.id })).body, { error: "clip_not_found" }, name);
  }
  assertEquals((await stranger.call("report-clip", { clip_id: clip.id, reason: "other" })).body, {
    error: "clip_not_found",
  });
});

Deno.test("reports work from a link and from the app", async () => {
  const host = await Person.signUp("Host");
  const match = newMatch();
  await host.rpc("sync_match", { p_match: match.json });
  const clip = await upload(host, match);
  const token = (await host.call("create-share", { clip_id: clip.id })).body.url.split("/").pop();
  assertEquals((await callPublic("report-clip", { token, reason: "child", details: "please check" })).body, {
    result: "reported",
  });
  assertEquals((await callPublic("report-clip", { token, reason: "nonsense" })).body, { error: "invalid_reason" });
  assertEquals((await host.call("report-clip", { clip_id: clip.id, reason: "i_am_in_this" })).body, {
    result: "reported",
  });
});

Deno.test("two people using one invite: exactly one gets in", async () => {
  const [host, a, b] = await Promise.all(["Host", "A", "B"].map((name) => Person.signUp(name)));
  const match = newMatch();
  await host.rpc("sync_match", { p_match: match.json });
  const { body } = await host.rpc("create_invite", { p_match: match.id, p_player: match.guest });
  const results = await Promise.all([a, b].map((person) => person.rpc("join_match", { p_token: body.token })));
  assertEquals(results.map((r) => r.status).sort(), [200, 404]);
});

Deno.test("database errors reach the app with a code and status", async () => {
  const [host, young] = await Promise.all([Person.signUp("Host"), Person.signUp("Young", false)]);
  const early = await young.rpc("sync_match", { p_match: newMatch().json });
  assertEquals([early.status, early.body.message], [403, "age_not_confirmed"]);
  const wrong = await host.rpc("join_match", { p_token: "wrong" });
  assertEquals([wrong.status, wrong.body.message], [404, "invite_not_valid"]);
});
