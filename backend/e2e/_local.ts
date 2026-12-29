// Talks to the backend started by scripts/start.sh, the way the iPhone app will.
import { Storage } from "../supabase/functions/_shared/storage.ts";

async function output(command: string, args: string[], input?: string): Promise<string> {
  const child = new Deno.Command(command, { args, stdin: input ? "piped" : "null", stdout: "piped", stderr: "piped" })
    .spawn();
  if (input) {
    const writer = child.stdin.getWriter();
    await writer.write(new TextEncoder().encode(input));
    await writer.close();
  }
  const { success, stdout, stderr } = await child.output();
  if (!success) throw new Error(`${command} failed: ${new TextDecoder().decode(stderr)}`);
  return new TextDecoder().decode(stdout).trim();
}

const root = new URL("..", import.meta.url).pathname;
const status = JSON.parse(await output("supabase", ["status", "-o", "json", "--workdir", root]));
export const API: string = status.API_URL;
if (!/^http:\/\/(127\.0\.0\.1|localhost):/.test(API)) throw new Error(`refusing to test against ${API}`);

const settings: Record<string, string> = Object.fromEntries(
  (await Deno.readTextFile(`${root}supabase/functions/.env`)).split("\n")
    .filter((line) => /^[A-Z]/.test(line)).map((
      line,
    ) => [line.slice(0, line.indexOf("=")), line.slice(line.indexOf("=") + 1)]),
);
export const SHARE_PAGE_KEY = settings.SHARE_PAGE_KEY;
export const CRON_KEY = settings.CRON_KEY;

/** Direct access to the stand-in file server, to check what is really there. */
export const files = new Storage({
  endpoint: settings.R2_PUBLIC_ENDPOINT,
  publicEndpoint: settings.R2_PUBLIC_ENDPOINT,
  bucket: settings.R2_BUCKET,
  accessKeyId: settings.R2_ACCESS_KEY_ID,
  secretAccessKey: settings.R2_SECRET_ACCESS_KEY,
});

/** Run SQL as the database owner. */
export const sql = (text: string) =>
  output(
    "docker",
    ["exec", "-i", "supabase_db_rallytally", "psql", "-U", "postgres", "-qtAX", "-v", "ON_ERROR_STOP=1"],
    text,
  );

export interface Reply {
  status: number;
  // deno-lint-ignore no-explicit-any
  body: any;
}

async function send(path: string, init: RequestInit): Promise<Reply> {
  const response = await fetch(`${API}${path}`, init);
  const text = await response.text();
  try {
    return { status: response.status, body: JSON.parse(text) };
  } catch {
    return { status: response.status, body: text };
  }
}

/** Call an Edge Function without a login. */
export const callPublic = (name: string, body: unknown, headers: Record<string, string> = {}) =>
  send(`/functions/v1/${name}`, {
    method: "POST",
    headers: { "content-type": "application/json", ...headers },
    body: JSON.stringify(body),
  });

export class Person {
  private constructor(readonly id: string, readonly token: string) {}

  static async signUp(name: string, adult = true): Promise<Person> {
    const email = `${crypto.randomUUID()}@example.com`;
    const password = crypto.randomUUID();
    const admin = {
      apikey: status.SERVICE_ROLE_KEY,
      authorization: `Bearer ${status.SERVICE_ROLE_KEY}`,
      "content-type": "application/json",
    };
    const created = await send("/auth/v1/admin/users", {
      method: "POST",
      headers: admin,
      body: JSON.stringify({ email, password, email_confirm: true }),
    });
    const login = await send("/auth/v1/token?grant_type=password", {
      method: "POST",
      headers: { apikey: status.ANON_KEY, "content-type": "application/json" },
      body: JSON.stringify({ email, password }),
    });
    if (!login.body.access_token) throw new Error(`sign-up failed: ${JSON.stringify([created, login])}`);
    const person = new Person(created.body.id, login.body.access_token);
    await person.rest(`profiles?id=eq.${person.id}`, "PATCH", { display_name: name });
    if (adult) await person.rpc("confirm_adult", { p_version: "test" });
    return person;
  }

  private headers = () => ({
    apikey: status.ANON_KEY,
    authorization: `Bearer ${this.token}`,
    "content-type": "application/json",
  });
  call = (name: string, body: unknown) => callPublic(name, body, this.headers());
  rpc = (name: string, args: unknown) => this.rest(`rpc/${name}`, "POST", args);
  rest = (path: string, method = "GET", body?: unknown) =>
    send(`/rest/v1/${path}`, {
      method,
      headers: this.headers(),
      body: body === undefined ? undefined : JSON.stringify(body),
    });
}

export function newMatch(revision = 1) {
  const id = crypto.randomUUID(),
    me = crypto.randomUUID(),
    guest = crypto.randomUUID(),
    highlight = crypto.randomUUID();
  return {
    id,
    me,
    guest,
    highlight,
    json: {
      id,
      revision,
      sport: "tennis",
      format: "singles",
      started_at: "2027-05-01T15:00:00Z",
      score: { sets: [[6, 4]] },
      players: [{ id: me, name: "Me", side: 1, is_me: true }, { id: guest, name: "Sam", side: 2 }],
      stats: [{ player_id: me, stats: { shots: 120 } }],
      highlights: [{
        id: highlight,
        player_id: me,
        kind: "winner",
        title: "Backhand winner",
        at_ms: 61000,
        angles: [{ phone: 1 }, { phone: 2 }],
      }],
    },
  };
}

export const video = (size = 50_000) => crypto.getRandomValues(new Uint8Array(size));

export const put = async (url: string, bytes: Uint8Array<ArrayBuffer>, contentType = "video/mp4") => {
  const response = await fetch(url, { method: "PUT", headers: { "content-type": contentType }, body: bytes });
  await response.body?.cancel();
  return response.status;
};

/** Reserve, upload and finish one clip. */
export async function upload(person: Person, match: ReturnType<typeof newMatch>, purpose = "share") {
  const bytes = video();
  const reserved = await person.call("create-upload", {
    match_id: match.id,
    highlight_id: match.highlight,
    purpose,
    content_type: "video/mp4",
    size_bytes: bytes.length,
  });
  if (reserved.status !== 200) throw new Error(`create-upload: ${JSON.stringify(reserved)}`);
  const stored = await put(reserved.body.upload_url, bytes);
  if (stored !== 200) throw new Error(`upload: ${stored}`);
  const finished = await person.call("finish-upload", { clip_id: reserved.body.clip_id });
  if (finished.status !== 200) throw new Error(`finish-upload: ${JSON.stringify(finished)}`);
  return {
    id: reserved.body.clip_id as string,
    bytes,
    key: await sql(`select storage_key from clips where id = '${reserved.body.clip_id}'`),
  };
}
