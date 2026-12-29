import { rpc } from "../_shared/db.ts";
import { requireUser, serve } from "../_shared/http.ts";
import { Storage, UPLOAD_LINK_SECONDS } from "../_shared/storage.ts";

serve(async (body, request) => {
  const user = await requireUser(request);
  const contentType = body.oneOf("content_type", ["video/mp4", "video/quicktime"]);
  const size = body.positiveInteger("size_bytes");
  const reserved = await rpc<{ clip_id: string; storage_key: string }>("reserve_upload", {
    p_user: user,
    p_match: body.uuid("match_id"),
    p_highlight: body.uuid("highlight_id"),
    p_purpose: body.oneOf("purpose", ["share", "relay"]),
    p_content_type: contentType,
    p_size: size,
  });
  return {
    clip_id: reserved.clip_id,
    upload_url: await Storage.fromEnv().uploadLink(reserved.storage_key, contentType, size),
    headers: { "content-type": contentType },
    expires_in: UPLOAD_LINK_SECONDS,
  };
});
