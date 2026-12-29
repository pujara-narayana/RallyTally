export function env(name: string): string {
  const value = Deno.env.get(name);
  if (!value) throw new Error(`missing setting: ${name}`);
  return value;
}

/** Supabase now provides server keys as a JSON list and keeps the old single key for older projects. */
export function serverKey(): string {
  const keys = Deno.env.get("SUPABASE_SECRET_KEYS");
  if (keys) {
    const key = JSON.parse(keys).default;
    if (key) return key;
  }
  return env("SUPABASE_SERVICE_ROLE_KEY");
}
