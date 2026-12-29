import { admin, rpc } from "../_shared/db.ts";
import { deleteQueuedFiles } from "../_shared/deletions.ts";
import { requireUser, serve } from "../_shared/http.ts";
import { Storage } from "../_shared/storage.ts";

serve(async (body, request) => {
  const user = await requireUser(request);
  body.oneOf("confirm", ["DELETE"]);
  await rpc("prepare_account_deletion", { p_user: user });
  const { error } = await admin().auth.admin.deleteUser(user);
  if (error) throw error;
  // The account is gone at this point. Any video that fails to delete stays queued for the nightly job.
  try {
    await deleteQueuedFiles(Storage.fromEnv(), 500);
  } catch (error) {
    console.error("files left for the nightly job:", error);
  }
  return { result: "account_deleted" };
});
