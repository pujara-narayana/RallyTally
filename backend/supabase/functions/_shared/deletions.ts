import { rpc } from "./db.ts";
import type { Storage } from "./storage.ts";

/** Deletes queued videos from storage. Failures stay in the queue and are retried by the nightly job. */
export async function deleteQueuedFiles(storage: Storage, max: number): Promise<{ deleted: number; failed: number }> {
  const keys = await rpc<string[]>("take_file_deletions", { p_max: max });
  const results = await Promise.all(keys.map(async (key) => {
    let problem: string | null = null;
    try {
      await storage.remove(key);
    } catch (error) {
      problem = String(error);
      console.error(`could not delete ${key}: ${problem}`);
    }
    await rpc("finish_file_deletion", { p_key: key, p_error: problem });
    return problem === null;
  }));
  const deleted = results.filter(Boolean).length;
  return { deleted, failed: results.length - deleted };
}
