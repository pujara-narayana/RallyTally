import { rpc } from "../_shared/db.ts";
import { deleteQueuedFiles } from "../_shared/deletions.ts";
import { requireUser, serve } from "../_shared/http.ts";
import { Storage } from "../_shared/storage.ts";

// The clip's owner turns off its links. Anyone else in the match removes the clip completely.
serve(async (body, request) => {
  const user = await requireUser(request);
  const outcome = await rpc<{ result: string }>("revoke_share", { p_user: user, p_clip: body.uuid("clip_id") });
  if (outcome.result === "clip_removed") {
    // The link is already dead. Deleting the video now also stops anyone who had it open.
    await deleteQueuedFiles(Storage.fromEnv(), 50);
  }
  return outcome;
});
