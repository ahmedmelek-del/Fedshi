// score-suggestions: scores new local buyer suggestions with the Claude API and saves them to review_scores.
// Called every 5 minutes by pg_cron (job "review-score-suggestions-5m") with the x-scorer-secret header.
// v1.4 (17 Dec 2026): judge 75% (novelty 50 / wow 25 / video 25) + data 25%: ghost-test pass rate of the product type
// shrunk toward its parent category (cat_win_rate); +10 if the same item passed a test before with no fail; +8 if it
// sold 20+ orders in its first month on Fedshi; minus a delivery-rejection penalty: for kids' items from the identity
// reader's tag (prank/party -15, kid-impulse toy -12, gift toy or parent need 0), otherwise from the parent category's
// rejection rate on the app (0 at 22%, -10 at 34% or more).
// Settings (public.settings): review_scorer_enabled, review_scorer_model, review_scorer_effort, review_scorer_batch.
// Secrets: ANTHROPIC_API_KEY (edge function secret); review_scorer_secret (vault, sent by the cron job).
import Anthropic from "npm:@anthropic-ai/sdk";
import { createClient } from "npm:@supabase/supabase-js@2";

const MODEL_VERSION = "v1.4-api-2026-12-17";
const JUDGE_WEIGHTS: Record<string, number> = { novelty: 0.5, wow: 0.25, video: 0.25 };
const JUDGE_SHARE = 0.75, DATA_SHARE = 0.25;
const PASSED_BEFORE_BONUS = 10, APP_SELLER_BONUS = 8, APP_SELLER_MIN_O30 = 20;
const REJ_BASE = 0.22, REJ_SPAN = 0.12, REJ_MAX_PENALTY = 10;
const INTENT_PENALTY: Record<string, number> = { prank_party: 15, kid_impulse: 12, gift_toy: 0, parent_need: 0 };

// Delivery-rejection penalty (points) and its reason.
function rejectionPenalty(r: Row): { pts: number; why: string | null; flag: string | null } {
  const bi = r.buyer_intent as string | null;
  if (bi && bi in INTENT_PENALTY) {
    const pts = INTENT_PENALTY[bi];
    if (bi === "prank_party") return { pts, why: "Prank or party toy: these are refused at delivery about 45% of the time", flag: "high_rejection_toy" };
    if (bi === "kid_impulse") return { pts, why: "Toy a child wants from an ad (toy cars, consoles, toy guns): often refused at delivery", flag: "high_rejection_toy" };
    return { pts: 0, why: null, flag: null }; // parents' own choice: kept at delivery like other items
  }
  const rr = Number(r.cat_rejection_rate);
  if (!Number.isFinite(rr)) return { pts: 0, why: null, flag: null };
  const pts = Math.round(REJ_MAX_PENALTY * clip((rr - REJ_BASE) / REJ_SPAN));
  if (pts < 3) return { pts, why: null, flag: null };
  return { pts, why: `${r.cat_name ?? "This category"} orders are refused at delivery ${Math.round(100 * rr)}% of the time`, flag: "high_rejection_category" };
}
const TIERS: [string, number][] = [["A", 55], ["B", 40], ["C", 28], ["D", 0]];
const ANGLES = ["wow", "problem_solver", "mass_appeal", "gift", "seasonal", "video_friendly", "car", "kitchen", "home",
  "health", "baby", "beauty_device", "tools", "outdoor"];
const NOTES = ["low_value", "kids_toy", "consumable", "sized", "cosmetic", "bulky", "fragile", "not_product"];

const SYSTEM = `You judge one product suggestion for Fedshi, an Iraqi social-commerce company. Resellers sell to Iraqi
cash-on-delivery buyers through short video ads. A "winner" passes the ghost test (resellers' ad campaigns); about 31% do.
Sourcing prices are in IQD (about 1,300 IQD = $1); resellers sell at about 1.5-3x the sourcing price.

Score the item on its own merits from its photo, Arabic name, price, product type and notes. Give each score 1-5:
- novelty: how rare the item is in ordinary Iraqi shops and pages. 5 = rarely seen, 3 = a few pages sell it, 1 = in every
  shop. Be strict: generic gadgets every phone, car or home shop sells score 1-2.
- wow: wow factor or a clear problem solved, something that stops the scroll.
- video: how easy it is to make a convincing short video ad (visible demo, before/after, mechanism).
- mass: mass-market appeal for Iraqi households.
- look: perceived value from the photo. 1 = looks like a cheap 5k item, 5 = clearly worth paying for.
- season: fit for the current season in Iraq (summer heat and dust, cold Dec-Feb, Ramadan and Eid, school).
Cheap impulse items with a clear demo often win, so a low price or simple build is no reason to score low.
Mass, season and look did not predict winners in the backtest, so don't let them pull the other scores.

Also give:
- why: one short English reason, shown to the reviewer.
- angles: 1-3 selling-angle tags for testers.
- x: an optional note (never an automatic rejection), or null.`;

const SCHEMA = {
  type: "object",
  additionalProperties: false,
  required: ["novelty", "wow", "video", "mass", "look", "season", "why", "angles", "x"],
  properties: {
    novelty: { type: "integer", enum: [1, 2, 3, 4, 5] },
    wow: { type: "integer", enum: [1, 2, 3, 4, 5] },
    video: { type: "integer", enum: [1, 2, 3, 4, 5] },
    mass: { type: "integer", enum: [1, 2, 3, 4, 5] },
    look: { type: "integer", enum: [1, 2, 3, 4, 5] },
    season: { type: "integer", enum: [1, 2, 3, 4, 5] },
    why: { type: "string" },
    angles: { type: "array", items: { type: "string", enum: ANGLES } },
    x: { anyOf: [{ type: "string", enum: NOTES }, { type: "null" }] },
  },
};

type Row = Record<string, any>;
type Judge = { novelty: number; wow: number; video: number; mass: number; look: number; season: number; why: string;
  angles: string[]; x: string | null };

const clip = (v: number) => Math.max(0, Math.min(1, v));

function scoreOne(r: Row, j: Judge, model: string) {
  const jn = (Object.entries(JUDGE_WEIGHTS).reduce((s, [k, w]) => s + w * (j as any)[k], 0) - 1) / 4;
  const pt = clip(((r.cat_win_rate ?? r.ptype_win_rate) - 0.2) / 0.25);
  const rej = rejectionPenalty(r);
  const passedBefore = r.item_passed > 0 && r.item_failed === 0;
  const o30 = r.item_app_orders_30d;
  const appSeller = o30 !== null && o30 !== undefined && o30 >= APP_SELLER_MIN_O30;
  let s = 100 * (JUDGE_SHARE * jn + DATA_SHARE * pt) + (passedBefore ? PASSED_BEFORE_BONUS : 0) +
    (appSeller ? APP_SELLER_BONUS : 0) - rej.pts;
  s = Math.round(Math.min(100, Math.max(0, s)));
  const tier = TIERS.find(([, cut]) => s >= cut)![0];

  const flags: string[] = [];
  if (r.item_failed) flags.push("failed_previous_test");
  if (r.item_passed) flags.push("passed_before");
  if (r.item_in_testing) flags.push("in_testing");
  if (r.item_in_app || r.item_delivered) flags.push("already_in_app");
  if (r.item_open_suggestions) flags.push("duplicate_open");
  if (rej.flag) flags.push(rej.flag);

  const reasons: string[] = [];
  if (j.why) reasons.push(j.why);
  if (j.novelty >= 4) reasons.push("Rarely seen in Iraqi shops");
  else if (j.novelty <= 2) reasons.push("Common in Iraqi shops");
  if (j.wow >= 4 && j.video >= 4) reasons.push("Strong wow factor and easy to show in a video");
  else if (j.video <= 2) reasons.push("Hard to show in a video ad");
  if (rej.why) reasons.push(rej.why);
  if (r.cat_win_rate != null && r.cat_tests >= 20) {
    reasons.push(`Items like this (${r.product_type ?? r.cat_name ?? "same type"}) win about ${Math.round(100 * r.cat_win_rate)}% of ghost tests`);
  } else if (r.ptype_tests >= 5) {
    reasons.push(`Product type wins ${Math.round(100 * r.ptype_win_rate)}% of ghost tests (${r.ptype_tests} tests)`);
  }
  if (r.item_passed) reasons.push(`Same item passed ${r.item_passed} ghost test(s) before`);
  if (appSeller) reasons.push(`Same item sold ${o30} orders in its first month on Fedshi`);
  else if (r.item_in_app) {
    reasons.push("Same item is already on the Fedshi app" + (o30 != null ? ` (${o30} orders in its first month)` : ""));
  }
  if (r.item_failed) {
    reasons.push(`Same item failed ${r.item_failed} ghost test(s) before (weak signal: retests still win about 1 in 4)`);
  }
  if (j.x) reasons.push(`Judge note: ${j.x.replaceAll("_", " ")}`);

  const sigKeys = ["ptype_win_rate", "ptype_tests", "buyer_win_rate", "buyer_tests", "item_passed", "item_failed",
    "item_in_testing", "item_prior_suggestions", "item_open_suggestions", "item_delivered", "item_in_app",
    "item_app_orders_30d", "item_app_orders_lifetime", "cat_name", "cat_win_rate", "cat_tests", "cat_rejection_rate",
    "buyer_intent"];
  return {
    suggestion_id: r.suggestion_id, ticket_id: r.ticket_id, model_version: `${MODEL_VERSION}/${model}`, score: s, tier,
    judge: { wow: j.wow, video: j.video, novelty: j.novelty, mass: j.mass, look: j.look, season: j.season, why: j.why, x: j.x },
    signals: Object.fromEntries(sigKeys.filter((k) => k in r).map((k) => [k, r[k]])),
    flags, reasons: reasons.slice(0, 6), angles: (j.angles || []).slice(0, 3),
  };
}

// iPhone photos arrive as HEIC/HEIF, which the recognition API and Claude can't read (first seen 20 Dec 2026,
// SUG-18503/18505). Supabase Storage converts them to JPEG on the fly through its render endpoint.
function aiImageUrl(url: string): string {
  if (!url || !/\.(heic|heif)(\?|$)/i.test(url) || !url.includes("/storage/v1/object/public/")) return url;
  return url.split("?")[0].replace("/storage/v1/object/public/", "/storage/v1/render/image/public/") + "?width=1600&quality=80";
}

async function imageBlock(url: string) {
  // Send the photo as base64 so a slow or unusual image host can't fail the request.
  const res = await fetch(aiImageUrl(url), { signal: AbortSignal.timeout(15000) });
  if (!res.ok) throw new Error(`photo ${res.status}`);
  let type = (res.headers.get("content-type") || "").split(";")[0].trim();
  if (!["image/jpeg", "image/png", "image/gif", "image/webp"].includes(type)) type = "image/jpeg";
  const buf = new Uint8Array(await res.arrayBuffer());
  if (buf.byteLength > 4_500_000) throw new Error("photo too large");
  let bin = "";
  for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode(...buf.subarray(i, i + 0x8000));
  return { type: "image" as const, source: { type: "base64" as const, media_type: type as any, data: btoa(bin) } };
}

async function judgeOne(client: Anthropic, model: string, effort: string, r: Row): Promise<Judge> {
  const month = new Date().toLocaleString("en-US", { month: "long", timeZone: "Asia/Baghdad" });
  const text = [
    `Current month in Iraq: ${month}.`,
    `Ticket: ${r.ticket_id}`,
    `Name (Arabic): ${r.name ?? ""}`,
    `Sourcing price: ${r.price_iqd ?? "unknown"} IQD`,
    `Product type: ${r.product_type ?? "unknown"}${r.seasonal_type ? " (seasonal type)" : ""}`,
    `Has a video: ${r.has_video ? "yes" : "no"}`,
    `Buyer's notes: ${(r.notes ?? "").toString().slice(0, 500)}`,
  ].join("\n");
  const content: any[] = [];
  if (r.image_url) {
    try { content.push(await imageBlock(r.image_url)); }
    catch { content.push({ type: "text", text: "(The photo could not be loaded. Judge from the text only.)" }); }
  } else content.push({ type: "text", text: "(No photo.)" });
  content.push({ type: "text", text });

  // Server-side refusal fallbacks exist for Opus/Sonnet/Fable, not for Haiku 5.5.
  const fb = model.startsWith("claude-haiku") ? {} : { betas: ["server-side-fallback-2026-07-01"], fallbacks: "default" };
  const response: any = await client.beta.messages.create({
    model,
    max_tokens: 16000,
    ...fb,
    system: SYSTEM,
    output_config: { effort, format: { type: "json_schema", schema: SCHEMA } },
    messages: [{ role: "user", content }],
  } as any);
  if (response.stop_reason === "refusal") throw new Error(`refused (${response.stop_details?.category ?? "unknown"})`);
  const out = response.content.find((b: any) => b.type === "text")?.text;
  if (!out) throw new Error(`no answer (stop_reason ${response.stop_reason})`);
  const j = JSON.parse(out) as Judge;
  for (const k of Object.keys(JUDGE_WEIGHTS)) if (typeof (j as any)[k] !== "number") throw new Error(`missing ${k}`);
  return j;
}

Deno.serve(async (req) => {
  const db = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!,
    { auth: { persistSession: false } });
  // The caller's x-scorer-secret must match the vault secret "review_scorer_secret" (checked in the database).
  const { data: ok } = await db.rpc("review_scorer_secret_ok", { p: req.headers.get("x-scorer-secret") ?? "" });
  if (ok !== true) return new Response("not allowed", { status: 401 });
  const { data: st } = await db.from("settings").select("key,value").like("key", "review_scorer_%");
  const cfg = Object.fromEntries((st ?? []).map((s: any) => [s.key, s.value]));
  const body = await req.json().catch(() => ({}));
  if (cfg.review_scorer_enabled !== "true" && !body.force) return Response.json({ skipped: "disabled" });
  const apiKey = Deno.env.get("ANTHROPIC_API_KEY");
  if (!apiKey) return Response.json({ skipped: "no ANTHROPIC_API_KEY secret" });

  const model = body.model || cfg.review_scorer_model || "claude-opus-5-5";
  const effort = cfg.review_scorer_effort || "medium";
  const batch = Math.min(Number(body.limit || cfg.review_scorer_batch || 12), 40);
  const { data: rows, error } = await db.rpc("review_pending", { max_rows: batch });
  if (error) return Response.json({ error: error.message }, { status: 500 });
  const pending = (rows ?? []) as Row[];
  if (!pending.length) return Response.json({ scored: 0 });

  const client = new Anthropic({ apiKey });
  const saved: any[] = [], failed: any[] = [];
  const queue = [...pending];
  await Promise.all(Array.from({ length: 4 }, async () => {
    for (let r = queue.shift(); r; r = queue.shift()) {
      try { saved.push(scoreOne(r, await judgeOne(client, model, effort, r), model)); }
      catch (e) { failed.push({ ticket: r.ticket_id, error: String((e as Error).message ?? e).slice(0, 200) }); }
    }
  }));
  if (saved.length) {
    const { error: e2 } = await db.rpc("review_save_scores", { rows: saved });
    if (e2) return Response.json({ error: e2.message, failed }, { status: 500 });
  }
  return Response.json({ model, scored: saved.length, failed,
    tiers: Object.fromEntries(TIERS.map(([t]) => [t, saved.filter((s) => s.tier === t).length])) });
});
