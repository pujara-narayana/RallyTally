// Checks file storage end to end with one tiny temporary file. Run it once against real R2 before going live:
//   deno run -A --env-file=<file with your R2 settings> scripts/check-storage.ts
import { Storage } from "../supabase/functions/_shared/storage.ts";

const storage = Storage.fromEnv();
const key = `clips/check-${crypto.randomUUID()}.mp4`;
const bytes = crypto.getRandomValues(new Uint8Array(2048));
let failed = false;

function report(name: string, ok: boolean, detail: unknown = "") {
  if (!ok) failed = true;
  console.log(`${ok ? "ok   " : "FAIL "} ${name}`, ok ? "" : detail);
}
async function put(link: string, body: Uint8Array<ArrayBuffer>, type = "video/mp4"): Promise<number> {
  const response = await fetch(link, { method: "PUT", headers: { "content-type": type }, body });
  await response.body?.cancel();
  return response.status;
}

try {
  const link = await storage.uploadLink(key, "video/mp4", bytes.length);
  const wrongSize = await put(link, new Uint8Array(4096));
  report("a file of the wrong size is refused", wrongSize === 403, wrongSize);
  const wrongType = await put(link, bytes, "text/html");
  report("a file of the wrong type is refused", wrongType === 403, wrongType);
  const right = await put(link, bytes);
  report("the right file is accepted", right === 200, right);
  const found = await storage.find(key);
  report("size and type can be read back", found?.size === 2048 && found.contentType === "video/mp4", found);
  const seen = new Uint8Array(await (await fetch(await storage.viewLink(key))).arrayBuffer());
  report(
    "a view link returns the same file",
    seen.length === 2048 && seen.every((b, i) => b === bytes[i]),
    seen.length,
  );
} finally {
  await storage.remove(key);
}
report("a deleted file is gone", await storage.find(key) === null);
Deno.exit(failed ? 1 : 0);
