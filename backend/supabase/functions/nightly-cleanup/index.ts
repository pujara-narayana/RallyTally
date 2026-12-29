import { rpc } from "../_shared/db.ts";
import { deleteQueuedFiles } from "../_shared/deletions.ts";
import { requireKey, serve } from "../_shared/http.ts";
import { Storage } from "../_shared/storage.ts";

const MAX_BATCHES = 20;

serve(async (_body, request) => {
  await requireKey(request, "x-cron-key", "CRON_KEY");
  const expired = await rpc<{ clips: number; invites: number }>("expire_old_rows");
  const storage = Storage.fromEnv();
  const files = { deleted: 0, failed: 0 };
  for (let batch = 0; batch < MAX_BATCHES; batch++) {
    const { deleted, failed } = await deleteQueuedFiles(storage, 50);
    files.deleted += deleted;
    files.failed += failed;
    if (deleted + failed === 0) break;
  }
  // Shows up in the function logs, where a failed night can raise an alert.
  if (files.failed > 0) console.error(`nightly cleanup: ${files.failed} files could not be deleted`);
  return { expired, files };
});
