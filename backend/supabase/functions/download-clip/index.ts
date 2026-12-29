import { rpc } from "../_shared/db.ts";
import { requireUser, serve } from "../_shared/http.ts";
import { Storage, VIEW_LINK_SECONDS } from "../_shared/storage.ts";

// For people in the match: fetch another phone's angle, or their own shared clip.
serve(async (body, request) => {
  const user = await requireUser(request);
  const clip = await rpc<{ storage_key: string; content_type: string; size_bytes: number }>("resolve_clip", {
    p_user: user,
    p_clip: body.uuid("clip_id"),
  });
  return {
    video_url: await Storage.fromEnv().viewLink(clip.storage_key),
    content_type: clip.content_type,
    size_bytes: clip.size_bytes,
    expires_in: VIEW_LINK_SECONDS,
  };
});
