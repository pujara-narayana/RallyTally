import { rpc } from "../_shared/db.ts";
import { requireUser, serve } from "../_shared/http.ts";
import { sha256Hex } from "../_shared/tokens.ts";

const REASONS = ["i_am_in_this", "child", "harassment", "nudity", "violence", "other"] as const;

// Send `token` from a share link (no account needed), or `clip_id` with a login from inside the app.
serve(async (body, request) => {
  const fromLink = body.has("token");
  await rpc("record_report", {
    p_token_hash: fromLink ? await sha256Hex(body.text("token", 100)) : null,
    p_user: fromLink ? null : await requireUser(request),
    p_clip: fromLink ? null : body.uuid("clip_id"),
    p_reason: body.oneOf("reason", REASONS),
    p_details: body.has("details") ? body.text("details", 1000) : null,
  });
  return { result: "reported" };
});
