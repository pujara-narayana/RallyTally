import { assert, assertEquals } from "@std/assert";
import { ApiError, fromDatabase } from "../supabase/functions/_shared/errors.ts";
import { type Body, requireKey, respond } from "../supabase/functions/_shared/http.ts";
import { newToken, sameSecret, sha256Hex } from "../supabase/functions/_shared/tokens.ts";

async function call(handler: (body: Body, request: Request) => Promise<unknown>, init: RequestInit = {}) {
  const response = await respond(handler, new Request("http://test", { method: "POST", ...init }));
  return [response.status, await response.json()];
}

Deno.test("a result becomes JSON", async () => {
  assertEquals(await call((body) => Promise.resolve({ got: body.text("a", 5) }), { body: '{"a":"hi"}' }), [200, {
    got: "hi",
  }]);
});

Deno.test("only POST with a JSON object is accepted", async () => {
  const ok = () => Promise.resolve({});
  assertEquals(await call(ok, { method: "GET" }), [405, { error: "use_post" }]);
  for (const body of ["{", "[]", "null", '"text"']) {
    assertEquals(await call(ok, { body }), [400, { error: "invalid_json" }]);
  }
  assertEquals(await call(ok, { body: `{"a":"${"x".repeat(20_000)}"}` }), [413, { error: "request_too_large" }]);
});

Deno.test("bad fields are named", async () => {
  const cases: [(body: Body) => unknown, string][] = [
    [(b) => b.uuid("id"), '{"id":"1 or 1=1"}'],
    [(b) => b.positiveInteger("id"), '{"id":1.5}'],
    [(b) => b.positiveInteger("id"), '{"id":"5"}'],
    [(b) => b.positiveInteger("id"), '{"id":0}'],
    [(b) => b.oneOf("id", ["x"]), '{"id":"y"}'],
    [(b) => b.text("id", 3), '{"id":"long"}'],
    [(b) => b.flag("id"), '{"id":"yes"}'],
    [(b) => b.uuid("id"), "{}"],
  ];
  for (const [read, body] of cases) {
    assertEquals(await call((b) => Promise.resolve(read(b)), { body }), [400, { error: "invalid_id" }], body);
  }
});

Deno.test("internal errors are hidden from the caller", async () => {
  const log = console.error;
  console.error = () => {};
  try {
    assertEquals(await call(() => Promise.reject(new Error("password=hunter2"))), [500, { error: "server_error" }]);
  } finally {
    console.error = log;
  }
});

Deno.test("database errors keep their code and status", () => {
  const known = fromDatabase({ code: "PT403", message: "not_host" });
  assert(known instanceof ApiError);
  assertEquals([known.status, known.code], [403, "not_host"]);
  const invalid = fromDatabase({ code: "23514", message: "violates check constraint" });
  assert(invalid instanceof ApiError);
  assertEquals(invalid.code, "invalid_request");
  assert(!(fromDatabase({ code: "XX000", message: "boom" }) instanceof ApiError));
});

Deno.test("keys and tokens", async () => {
  assert(await sameSecret("abc", "abc"));
  assert(!await sameSecret("abd", "abc"));
  assert(!await sameSecret(null, "abc"));
  assertEquals(await sha256Hex("abc"), "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
  const tokens = new Set(Array.from({ length: 1000 }, newToken));
  assertEquals(tokens.size, 1000);
  for (const token of tokens) assert(/^[A-Za-z0-9_-]{32}$/.test(token));

  Deno.env.set("TEST_KEY", "right");
  await requireKey(new Request("http://test", { headers: { "x-key": "right" } }), "x-key", "TEST_KEY");
  assertEquals(await call((_, r) => requireKey(r, "x-key", "TEST_KEY"), { headers: { "x-key": "wrong" } }), [401, {
    error: "wrong_key",
  }]);
  assertEquals(await call((_, r) => requireKey(r, "x-key", "TEST_KEY")), [401, { error: "wrong_key" }]);
});
