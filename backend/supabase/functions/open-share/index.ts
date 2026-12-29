import { rpc } from "../_shared/db.ts";
import { requireKey, serve } from "../_shared/http.ts";
import { Storage, VIEW_LINK_SECONDS } from "../_shared/storage.ts";
import { sha256Hex } from "../_shared/tokens.ts";

// Called by the share web page's server, which holds SHARE_PAGE_KEY and limits how often one visitor can ask.
serve(async (body, request) => {
  await requireKey(request, "x-share-page-key", "SHARE_PAGE_KEY");
  const share = await rpc<Record<string, unknown>>("resolve_share", {
    p_token_hash: await sha256Hex(body.text("token", 100)),
  });
  // Named one by one, so internal ids and the file location can never slip out.
  return {
    title: share.title,
    kind: share.kind,
    sport: share.sport,
    format: share.format,
    played_on: share.played_on,
    score: share.score,
    players: share.players ?? [],
    content_type: share.content_type,
    link_expires_at: share.expires_at,
    video_url: await Storage.fromEnv().viewLink(share.storage_key as string),
    video_url_expires_in: VIEW_LINK_SECONDS,
  };
});
