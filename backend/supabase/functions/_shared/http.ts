import { admin } from "./db.ts";
import { env } from "./env.ts";
import { ApiError } from "./errors.ts";
import { sameSecret } from "./tokens.ts";

const MAX_BODY_BYTES = 16 * 1024;

type Handler = (body: Body, request: Request) => Promise<unknown>;

/** Runs a POST function: reads JSON, returns JSON, and hides internal errors from the caller. */
export function serve(handler: Handler): void {
  Deno.serve((request) => respond(handler, request));
}

export async function respond(handler: Handler, request: Request): Promise<Response> {
  try {
    if (request.method !== "POST") throw new ApiError(405, "use_post");
    return json(200, await handler(await readBody(request), request));
  } catch (error) {
    if (error instanceof ApiError) return json(error.status, { error: error.code });
    console.error(error);
    return json(500, { error: "server_error" });
  }
}

function json(status: number, value: unknown): Response {
  return Response.json(value, { status, headers: { "cache-control": "no-store" } });
}

async function readBody(request: Request): Promise<Body> {
  const text = await request.text();
  if (text.length > MAX_BODY_BYTES) throw new ApiError(413, "request_too_large");
  let value: unknown;
  try {
    value = text === "" ? {} : JSON.parse(text);
  } catch {
    throw new ApiError(400, "invalid_json");
  }
  if (typeof value !== "object" || value === null || Array.isArray(value)) throw new ApiError(400, "invalid_json");
  return new Body(value as Record<string, unknown>);
}

/** Typed access to request fields. A missing or wrong field becomes a 400 naming that field. */
export class Body {
  constructor(private readonly fields: Record<string, unknown>) {}

  has(name: string): boolean {
    return this.fields[name] !== undefined && this.fields[name] !== null;
  }
  uuid(name: string): string {
    const value = this.fields[name];
    if (typeof value === "string" && /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(value)) return value;
    throw new ApiError(400, `invalid_${name}`);
  }
  text(name: string, max: number): string {
    const value = this.fields[name];
    if (typeof value === "string" && value.length > 0 && value.length <= max) return value;
    throw new ApiError(400, `invalid_${name}`);
  }
  oneOf<T extends string>(name: string, choices: readonly T[]): T {
    const value = this.fields[name];
    if (choices.includes(value as T)) return value as T;
    throw new ApiError(400, `invalid_${name}`);
  }
  positiveInteger(name: string): number {
    const value = this.fields[name];
    if (Number.isSafeInteger(value) && (value as number) > 0) return value as number;
    throw new ApiError(400, `invalid_${name}`);
  }
  flag(name: string): boolean {
    const value = this.fields[name] ?? false;
    if (typeof value === "boolean") return value;
    throw new ApiError(400, `invalid_${name}`);
  }
}

/** The signed-in user's id. Asks the login service, so a deleted user is refused straight away. */
export async function requireUser(request: Request): Promise<string> {
  const token = /^Bearer (.+)$/i.exec(request.headers.get("authorization") ?? "")?.[1];
  if (!token) throw new ApiError(401, "not_signed_in");
  const { data, error } = await admin().auth.getUser(token);
  if (error || !data.user) throw new ApiError(401, "not_signed_in");
  return data.user.id;
}

/** For calls from our own servers: a shared key in a header. */
export async function requireKey(request: Request, header: string, setting: string): Promise<void> {
  if (!await sameSecret(request.headers.get(header), env(setting))) throw new ApiError(401, "wrong_key");
}
