import { createClient, type SupabaseClient } from "npm:@supabase/supabase-js@2.121.0";
import { env, serverKey } from "./env.ts";
import { fromDatabase } from "./errors.ts";

let client: SupabaseClient | undefined;

/** Uses the server key, which skips row-level security. Never pass it anything unchecked. */
export function admin(): SupabaseClient {
  client ??= createClient(env("SUPABASE_URL"), serverKey(), {
    auth: { persistSession: false, autoRefreshToken: false },
  });
  return client;
}

export async function rpc<T>(name: string, args: Record<string, unknown> = {}): Promise<T> {
  const { data, error } = await admin().rpc(name, args);
  if (error) throw fromDatabase(error);
  return data as T;
}
