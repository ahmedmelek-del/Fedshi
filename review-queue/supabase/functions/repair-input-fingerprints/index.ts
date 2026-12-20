// repair-input-fingerprints: fills photo fingerprints (CLIP + DINO) that the recognition pipeline left empty.
// Root cause (17 Dec 2026): process-input saves image_embeddings as 'completed' even when the recognition API
// returns no object or an error, so ~10% of inputs never get a fingerprint and the Supply Gate can't photo-check them
// (e.g. SUG-18262 = AFRQV passed). This job, every 5 minutes (pg_cron repair-input-fingerprints-5m):
// - takes inputs from public.input_fp_repair_queue() (completed rows with empty vectors, last 30 days);
// - tries each of the input's photos with the same recognition API and the same "best object" rule as process-input,
//   so the fingerprints are comparable with all others;
// - writes only into the empty image_embeddings row (dino_vec is filled by its trigger), then runs sync_inputs_vectors;
// - retries up to 3 times (now, +20 min, +2 h); then marks 'no_object' so the health check can show it;
// - if the recognition API is down, counts no attempt and stops (the health check flags the outage).
// No extra AI cost: one recognition API call per photo, the same call process-input makes.
import { createClient } from "npm:@supabase/supabase-js@2";

const ITEM_ID_API = "https://trendify-web-api.fedshi.ice.global/item-identification/embed";

type Embed = { kind: "ok"; clip: number[]; dino: number[]; label: string | null; score: number | null; count: number }
  | { kind: "no_objects" } | { kind: "bad_image"; detail: string } | { kind: "api_down"; detail: string };

// iPhone photos arrive as HEIC/HEIF, which the recognition API and Claude can't read (first seen 20 Dec 2026,
// SUG-18503/18505). Supabase Storage converts them to JPEG on the fly through its render endpoint.
function aiImageUrl(url: string): string {
  if (!url || !/\.(heic|heif)(\?|$)/i.test(url) || !url.includes("/storage/v1/object/public/")) return url;
  return url.split("?")[0].replace("/storage/v1/object/public/", "/storage/v1/render/image/public/") + "?width=1600&quality=80";
}

async function embed(url: string, apiKey: string): Promise<Embed> {
  const sendUrl = aiImageUrl(url);
  let res: Response;
  try {
    res = await fetch(ITEM_ID_API, {
      method: "POST",
      headers: { "X-API-Key": apiKey, "Content-Type": "application/json" },
      body: JSON.stringify({ image_urls: [sendUrl] }),
      signal: AbortSignal.timeout(60_000),
    });
  } catch (e) {
    return { kind: "api_down", detail: String((e as Error)?.message ?? e).slice(0, 160) };
  }
  if (res.status >= 500 || res.status === 401 || res.status === 403 || res.status === 429) {
    await res.body?.cancel();
    return { kind: "api_down", detail: `recognition API ${res.status}` };
  }
  if (!res.ok) { await res.body?.cancel(); return { kind: "bad_image", detail: `recognition API ${res.status}` }; }
  const data = await res.json().catch(() => null);
  const r = data?.results?.[sendUrl] ?? data?.results?.[url];
  if (!r) return { kind: "bad_image", detail: "no result for image" };
  if (r.error) return { kind: "bad_image", detail: String(r.error).slice(0, 160) };
  if (!r.objects?.length) return { kind: "no_objects" };
  // When no product is detected the API returns one "full_image" object (whole-photo embeddings) with no score.
  // process-input's best-object pick starts from null and needs score > 0, so it throws that fallback away:
  // that is the root cause of the empty fingerprints. Here: highest score, else the first object.
  const best = r.objects.reduce((b: any, o: any) => ((o.score ?? 0) > (b?.score ?? 0) ? o : b), r.objects[0]);
  if (!best?.clip_embedding?.length || !best?.dino_embedding?.length) {
    const shape = r.objects.slice(0, 3).map((o: any) =>
      `${o.label ?? "?"}:${Object.keys(o).map((k) => `${k}${Array.isArray(o[k]) ? `[${o[k].length}]` : ""}`).join("/")}`).join(" ");
    return { kind: "bad_image", detail: `missing embedding (${shape})`.slice(0, 300) };
  }
  return { kind: "ok", clip: best.clip_embedding, dino: best.dino_embedding, label: best.label ?? null,
    score: best.score ?? null, count: r.objects_count ?? r.objects.length };
}

Deno.serve(async (req) => {
  const db = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, {
    auth: { persistSession: false },
  });
  const { data: allowed } = await db.rpc("review_scorer_secret_ok", { p: req.headers.get("x-scorer-secret") ?? "" });
  if (allowed !== true) return new Response("not allowed", { status: 401 });

  const body = await req.json().catch(() => ({}));
  const { data: rows } = await db.from("settings").select("key, value").like("key", "input_fp_repair_%");
  const cfg = Object.fromEntries((rows ?? []).map((r: any) => [r.key, r.value]));
  if (cfg.input_fp_repair_enabled !== "true" && !body.force) return Response.json({ skipped: "disabled" });
  const apiKey = Deno.env.get("ITEM_IDENTIFICATION_API_KEY");
  if (!apiKey) return Response.json({ error: "ITEM_IDENTIFICATION_API_KEY not configured" }, { status: 500 });

  const batch = Math.min(Math.max(Number(body.limit ?? cfg.input_fp_repair_batch ?? 8), 1), 40);
  const maxAttempts = Number(cfg.input_fp_repair_max_attempts ?? 3);
  const { data: queue, error } = await db.rpc("input_fp_repair_queue", { p_limit: batch });
  if (error) return Response.json({ error: error.message }, { status: 500 });

  const out = { done: 0, retry_later: 0, no_object: 0, api_down: false as boolean | string };
  const now = () => new Date().toISOString();
  for (const item of (queue ?? []) as { input_id: string; urls: string[]; attempts: number }[]) {
    if (!item.urls?.length) {
      await db.from("input_fingerprint_repairs").upsert({ input_id: item.input_id, status: "no_photo", attempts: item.attempts,
        last_try_at: now(), note: "input has no photo", updated_at: now() });
      continue;
    }
    let fixed: { url: string; e: Extract<Embed, { kind: "ok" }> } | null = null;
    const notes: string[] = [];
    for (const url of item.urls.slice(0, 4)) {
      const r = await embed(url, apiKey);
      if (r.kind === "api_down") { out.api_down = r.detail; break; }
      if (r.kind === "ok") { fixed = { url, e: r }; break; }
      notes.push(r.kind === "no_objects" ? "no object detected" : r.detail);
    }
    if (out.api_down) break;
    const attempts = item.attempts + 1;
    if (fixed) {
      // Only fill rows that are still empty; never overwrite vectors written by the pipeline.
      const { error: upErr } = await db.from("image_embeddings").update({
        clip_embedding: fixed.e.clip, dino_embedding: fixed.e.dino,
        object_label: fixed.e.label, object_score: fixed.e.score, objects_count: fixed.e.count,
      }).eq("input_id", item.input_id).is("dino_vec", null);
      if (upErr) { notes.push(`save failed: ${upErr.message}`); fixed = null; }
    }
    const status = fixed ? "done" : attempts >= maxAttempts ? "no_object" : "pending";
    await db.from("input_fingerprint_repairs").upsert({
      input_id: item.input_id, status, attempts, last_try_at: now(),
      note: fixed ? (fixed.url === item.urls[0] ? "fixed on retry" : "fixed with another photo") : notes.join("; ").slice(0, 400),
      fixed_with_url: fixed?.url ?? null, updated_at: now(),
    });
    if (fixed) out.done++; else if (status === "no_object") out.no_object++; else out.retry_later++;
  }
  if (out.done) await db.rpc("sync_inputs_vectors", { p_limit: 2000 });
  return Response.json(out);
});
