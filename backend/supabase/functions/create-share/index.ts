import { rpc } from "../_shared/db.ts";
import { env } from "../_shared/env.ts";
import { requireUser, serve } from "../_shared/http.ts";
import { newToken, sha256Hex } from "../_shared/tokens.ts";

serve(async (body, request) => {
  const user = await requireUser(request);
  // Only the hash is stored. The full link exists here and on the owner's phone.
  const token = newToken();
  const link = await rpc<{ link_id: string; expires_at: string }>("create_share_link", {
    p_user: user,
    p_clip: body.uuid("clip_id"),
    p_token_hash: await sha256Hex(token),
    p_show_names: body.flag("show_names"),
  });
  return { ...link, url: `${env("SHARE_BASE_URL")}/${token}` };
});
