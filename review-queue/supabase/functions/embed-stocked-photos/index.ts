// embed-stocked-photos: photo fingerprints (DINO) for app products in stock, for the Supply Gate "already in app"
// photo check. Runs every 5 minutes (pg_cron job embed-stocked-photos-5m), a few products per run.
// - Only stocked products (stock > gate_l1_min_stock), from public.app_photo_queue().
// - Skips photo links that don't load (some old links are dead); a product with only dead links is retried hourly
//   without counting an attempt.
// - Tries up to 4 photos per product until the recognition API finds an object (the old job failed on
//   "No objects detected" and never tried another photo).
// - A product that fails app_photo_embed_max_attempts times is marked failed and skipped.
// - If the recognition API itself is down, nothing is counted as an attempt and the run stops.
// Writes only to public.app_photo_vectors. Settings: app_photo_embed_enabled / _batch / _max_attempts.
import { createClient } from "npm:@supabase/supabase-js@2";

const ITEM_ID_API = "https://trendify-web-api.fedshi.ice.global/item-identification/embed";

type Embed = { kind: "ok"; dino: number[]; label: string | null; score: number | null }
  | { kind: "no_objects" } | { kind: "bad_image"; detail: string } | { kind: "api_down"; detail: string };

async function photoLoads(url: string): Promise<boolean> {
  try {
    const r = await fetch(url, { method: "GET", headers: { Range: "bytes=0-1023" }, signal: AbortSignal.timeout(15_000) });
    await r.body?.cancel();
    return (r.ok || r.status === 206) && (r.headers.get("content-type") ?? "").startsWith("image/");
  } catch { return false; }
}

async function embed(url: string, apiKey: string): Promise<Embed> {
  let res: Response;
  try {
    res = await fetch(ITEM_ID_API, {
      method: "POST",
      headers: { "X-API-Key": apiKey, "Content-Type": "application/json" },
      body: JSON.stringify({ image_urls: [url] }),
      signal: AbortSignal.timeout(60_000),
    });
  } catch (e) {
    return { kind: "api_down", detail: String((e as Error)?.message ?? e).slice(0, 160) };
  }
  if (res.status >= 500 || res.status === 401 || res.status === 403 || res.status === 429) {
    return { kind: "api_down", detail: `recognition API ${res.status}` };
  }
  if (!res.ok) return { kind: "bad_image", detail: `recognition API ${res.status}` };
  const data = await res.json().catch(() => null);
  const r = data?.results?.[url];
  if (!r) return { kind: "bad_image", detail: "no result for image" };
  if (r.error) return { kind: "bad_image", detail: String(r.error).slice(0, 160) };
  if (!r.objects?.length) return { kind: "no_objects" };
  // Highest score, else the first object (the API's whole-photo "full_image" fallback has no score).
  const best = r.objects.reduce((b: any, o: any) => ((o.score ?? 0) > (b?.score ?? 0) ? o : b), r.objects[0]);
  if (!best?.dino_embedding?.length) return { kind: "bad_image", detail: "missing embedding" };
  return { kind: "ok", dino: best.dino_embedding, label: best.label ?? null, score: best.score ?? null };
}

Deno.serve(async (req) => {
  const db = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, {
    auth: { persistSession: false },
  });
  const { data: allowed } = await db.rpc("review_scorer_secret_ok", { p: req.headers.get("x-scorer-secret") ?? "" });
  if (allowed !== true) return new Response("not allowed", { status: 401 });

  const body = await req.json().catch(() => ({}));
  const { data: rows } = await db.from("settings").select("key, value").like("key", "app_photo_embed_%");
  const cfg = Object.fromEntries((rows ?? []).map((r: any) => [r.key, r.value]));
  if (cfg.app_photo_embed_enabled !== "true" && !body.force) return Response.json({ skipped: "disabled" });
  const apiKey = Deno.env.get("ITEM_IDENTIFICATION_API_KEY");
  if (!apiKey) return Response.json({ error: "ITEM_IDENTIFICATION_API_KEY not configured" }, { status: 500 });

  const batch = Math.min(Math.max(Number(body.limit ?? cfg.app_photo_embed_batch ?? 10), 1), 50);
  const maxAttempts = Number(cfg.app_photo_embed_max_attempts ?? 2);
  const { data: queue, error } = await db.rpc("app_photo_queue", { p_limit: batch });
  if (error) return Response.json({ error: error.message }, { status: 500 });

  const out = { done: 0, retry_later: 0, failed: 0, api_down: false as boolean | string };
  for (const item of (queue ?? []) as { product_fid: string; urls: string[] }[]) {
    let saved = false;
    const notes: string[] = [];
    for (const url of item.urls ?? []) {
      if (!(await photoLoads(url))) { notes.push("photo link does not load"); continue; }
      const r = await embed(url, apiKey);
      if (r.kind === "api_down") { out.api_down = r.detail; break; }
      if (r.kind === "ok") {
        await db.from("app_photo_vectors").upsert({
          product_fid: item.product_fid, image_url: url, dino_vec: JSON.stringify(r.dino),
          object_label: r.label, object_score: r.score, status: "done", error_message: null,
          source: "stocked_job", last_try_at: new Date().toISOString(), updated_at: new Date().toISOString(),
        });
        saved = true;
        out.done++;
        break;
      }
      notes.push(r.kind === "no_objects" ? "no object detected" : r.detail);
    }
    if (out.api_down) break;
    if (saved) continue;
    const { data: prev } = await db.from("app_photo_vectors").select("attempts").eq("product_fid", item.product_fid).maybeSingle();
    // Only dead links (or no photo yet): not the product's fault, retry later without counting an attempt.
    const onlyDeadLinks = notes.length === 0 || notes.every((n) => n === "photo link does not load");
    const attempts = (prev?.attempts ?? 0) + (onlyDeadLinks ? 0 : 1);
    const status = attempts >= maxAttempts ? "failed" : "pending";
    await db.from("app_photo_vectors").upsert({
      product_fid: item.product_fid, image_url: item.urls?.[0] ?? null, status, attempts,
      error_message: notes.join("; ").slice(0, 400) || "no photo", source: "stocked_job",
      last_try_at: new Date().toISOString(), updated_at: new Date().toISOString(),
    });
    if (status === "failed") out.failed++; else out.retry_later++;
  }
  const { count } = await db.from("app_photo_vectors").select("product_fid", { count: "exact", head: true }).eq("status", "done");
  return Response.json({ ...out, fingerprints_total: count });
});
