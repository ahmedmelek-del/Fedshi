// match-suggestions: product matching for the Supply Gate (shadow mode from 16 Dec 2026; since 17 Dec its in-app
// answers are used by the gate: a stocked app product that is the same, possibly the same, or does the same job without
// the new item being a clear upgrade holds the suggestion for review; see gate_inapp_match()).
// For each new suggestion, takes up to 3 candidates from match_pending() (same model code, near-identical standard
// name, or photo fingerprint 0.5-0.79), asks Haiku whether each pair is the same product, and asks Sonnet when Haiku
// is unsure or says variant (and, for app products, when it isn't sure they're different or says they do the same job). Saves verdicts to suggestion_match_shadow;
// this function itself changes no suggestion: the gate reads the in-app verdicts (setting match_inapp_hold_enabled).
// Called every 2 minutes by pg_cron (job "match-suggestions-2m") with the x-scorer-secret header.
// Settings: match_shadow_enabled, match_shadow_since, match_max_candidates, match_first_model, match_second_model.
import Anthropic from "npm:@anthropic-ai/sdk";
import { createClient } from "npm:@supabase/supabase-js@2";

// iPhone photos arrive as HEIC/HEIF, which the recognition API and Claude can't read (first seen 20 Dec 2026,
// SUG-18503/18505). Supabase Storage converts them to JPEG on the fly through its render endpoint.
function aiImageUrl(url: string): string {
  if (!url || !/\.(heic|heif)(\?|$)/i.test(url) || !url.includes("/storage/v1/object/public/")) return url;
  return url.split("?")[0].replace("/storage/v1/object/public/", "/storage/v1/render/image/public/") + "?width=1600&quality=80";
}

const SYSTEM = `You compare two product listings for Fedshi, an Iraqi e-commerce company, to stop the same product being
tested or bought twice. Each listing has a photo (sometimes only the box or a pile of stock), an Arabic name, an AI-read
model code and a price. Decide whether they are the same product:
- same: the same physical product a customer would receive, even if photographed differently, in a different box
  design, or by a different seller, and even if the names differ.
- variant: the same base product but a different size, capacity, colour set, pack count or model version.
- different: different products, even if they are the same kind of item (two different heaters are different).
- unsure: the photos don't show enough to tell.
Also answer, comparing A (the new suggestion) with B:
- same_job: true if A does the same job for the customer as B, so a customer who already has one would not need the
  other (two extension cord reels, two oil heaters, two over-sink dish racks), even if brand, colour or design differ.
  false if they solve different problems or are used in clearly different ways.
- clear_upgrade: true only if A is clearly better than B in a way a seller could advertise as new: notably bigger,
  longer, more powerful, more functions, or a new mechanism. A lower price, another brand or colour, or a few more
  sockets is not a clear upgrade.
Give a confidence from 0 to 100 and one short English reason naming what decided it.`;

const SCHEMA = {
  type: "object", additionalProperties: false, required: ["verdict", "same_job", "clear_upgrade", "confidence", "reason"],
  properties: {
    verdict: { type: "string", enum: ["same", "variant", "different", "unsure"] },
    same_job: { type: "boolean" },
    clear_upgrade: { type: "boolean" },
    confidence: { type: "integer" },
    reason: { type: "string" },
  },
};

Deno.serve(async (req) => {
  const db = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!,
    { auth: { persistSession: false } });
  const { data: ok } = await db.rpc("review_scorer_secret_ok", { p: req.headers.get("x-scorer-secret") ?? "" });
  if (ok !== true) return new Response("not allowed", { status: 401 });
  const { data: st } = await db.from("settings").select("key,value").like("key", "match_%");
  const cfg = Object.fromEntries((st ?? []).map((s: any) => [s.key, s.value]));
  const body = await req.json().catch(() => ({}));
  if (cfg.match_shadow_enabled !== "true" && !body.force) return Response.json({ skipped: "disabled" });
  const apiKey = Deno.env.get("ANTHROPIC_API_KEY");
  if (!apiKey) return Response.json({ skipped: "no ANTHROPIC_API_KEY secret" });
  const first = cfg.match_first_model || "claude-haiku-5-5";
  const second = cfg.match_second_model || "claude-sonnet-5-5";
  const client = new Anthropic({ apiKey, maxRetries: 6 }); // the API org allows few parallel calls: back off and retry

  const { data: todo, error } = await db.rpc("match_pending", { max_rows: Math.min(Number(body.limit || 4), 10) });
  if (error) return Response.json({ error: error.message }, { status: 500 });

  const sides = new Map<string, any>();
  async function side(ref: string) {
    if (sides.has(ref)) return sides.get(ref);
    const [{ data: img }, { data: idn }] = await Promise.all([
      db.rpc("pair_image", { p_ref: ref }),
      db.from("product_identity").select("model_codes,brand,specs").eq("ref", ref).maybeSingle(),
    ]);
    const r = (img ?? [])[0] ?? {};
    const { data: price } = ref.startsWith("SUG-")
      ? await db.from("buyer_suggestions").select("sourcing_price").eq("ticket_id", ref).maybeSingle()
      : { data: null };
    const s = { url: r.image_url, text: [`Arabic name: ${r.name ?? ""}`,
      `Model code: ${(idn?.model_codes ?? []).join(", ") || "none read"}`, `Brand: ${idn?.brand ?? "unknown"}`,
      `Specs: ${idn?.specs ?? "unknown"}`, `Price: ${price?.sourcing_price ?? "unknown"} IQD`].join("\n") };
    sides.set(ref, s);
    return s;
  }

  async function compare(model: string, a: any, b: any) {
    const resp: any = await client.messages.create({
      model, max_tokens: 3000, system: SYSTEM,
      output_config: { effort: "low", format: { type: "json_schema", schema: SCHEMA } },
      messages: [{ role: "user", content: [
        { type: "text", text: "Listing A" }, { type: "image", source: { type: "url", url: aiImageUrl(a.url) } }, { type: "text", text: a.text },
        { type: "text", text: "Listing B" }, { type: "image", source: { type: "url", url: aiImageUrl(b.url) } }, { type: "text", text: b.text },
      ] }],
    } as any);
    if (resp.stop_reason === "refusal") throw new Error("refused");
    const t = resp.content.find((x: any) => x.type === "text")?.text;
    if (!t) throw new Error(`no answer (${resp.stop_reason})`);
    return JSON.parse(t);
  }

  let checked = 0, sonnetCalls = 0, matches = 0;
  for (const s of (todo ?? []) as any[]) {
    const rows: any[] = [];
    let err: string | null = null;
    try {
      const me = await side(s.ref);
      for (const c of s.candidates ?? []) {
        const other = await side(c.cand_ref);
        if (!me.url || !other.url) continue;
        const h = await compare(first, me, other);
        const row: any = { ...c, haiku_verdict: h.verdict, haiku_reason: h.reason, final_verdict: h.verdict,
          same_job: h.same_job, clear_upgrade: h.clear_upgrade };
        // Sonnet only where it changes outcomes (19 Dec 2026, cost cut): app products (they can hold a suggestion) when
        // Haiku isn't sure they're different or says they do the same job; past suggestions only when Haiku says
        // variant or unsure (Haiku's "same" agreed with Sonnet 93% of the time in the first 48 h).
        const needSonnet = c.cand_kind === "app"
          ? (h.verdict !== "different" || (h.same_job && !h.clear_upgrade))
          : (h.verdict === "variant" || h.verdict === "unsure");
        if (needSonnet) {
          const so = await compare(second, me, other);
          sonnetCalls++;
          Object.assign(row, { sonnet_verdict: so.verdict, sonnet_reason: so.reason, final_verdict: so.verdict,
            same_job: so.same_job, clear_upgrade: so.clear_upgrade });
        }
        if (row.final_verdict !== "different") matches++;
        rows.push(row);
      }
    } catch (e) { err = String((e as Error).message ?? e).slice(0, 200); }
    // A failed run is saved with its error only when nothing was checked, so it is retried by hand, not in a loop.
    await db.rpc("match_shadow_save", { p_ref: s.ref, p_rows: rows, p_error: err });
    checked++;
  }
  return Response.json({ checked, sonnet_calls: sonnetCalls, possible_matches: matches });
});
