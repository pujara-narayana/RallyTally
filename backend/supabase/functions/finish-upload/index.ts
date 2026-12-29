import { admin, rpc } from "../_shared/db.ts";
import { ApiError, fromDatabase } from "../_shared/errors.ts";
import { requireUser, serve } from "../_shared/http.ts";
import { Storage } from "../_shared/storage.ts";

serve(async (body, request) => {
  const user = await requireUser(request);
  const clipId = body.uuid("clip_id");
  const { data: clip, error } = await admin().from("clips")
    .select("storage_key, content_type, size_bytes, status").eq("id", clipId).eq("owner_id", user).maybeSingle();
  if (error) throw fromDatabase(error);
  if (!clip) throw new ApiError(404, "clip_not_found");

  // The upload link already fixes type and size. This checks what really arrived.
  if (clip.status === "pending") {
    const file = await Storage.fromEnv().find(clip.storage_key);
    if (!file) throw new ApiError(409, "file_not_uploaded");
    if (file.size !== clip.size_bytes || file.contentType !== clip.content_type) {
      const { error } = await admin().from("clips").delete().eq("id", clipId);
      if (error) throw fromDatabase(error);
      throw new ApiError(409, "wrong_file");
    }
  }
  return await rpc("complete_upload", { p_user: user, p_clip: clipId });
});
