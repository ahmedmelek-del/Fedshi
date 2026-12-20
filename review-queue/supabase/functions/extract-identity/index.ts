// extract-identity: reads what each product IS from its photo and name (model code, brand, standard English name),
// so the Supply Gate can compare products instead of pictures. Box photos, piles of stock and different angles
// don't match by image, but the model code printed on the box and the product's standard name do.
// Called every minute by pg_cron (job "identity-extract-1m") with the x-scorer-secret header.
// Settings: identity_enabled, identity_model (default claude-haiku-5-5), identity_batch.
// Secrets: ANTHROPIC_API_KEY (edge function secret); review_scorer_secret (vault, sent by the cron job).
import Anthropic from "npm:@anthropic-ai/sdk";
import { createClient } from "npm:@supabase/supabase-js@2";

const SYSTEM = `You identify one product for Fedshi, an Iraqi e-commerce company, so the same product can be found again
when another buyer suggests it with a different photo or name. Look at the photo (the product itself, or its box or
label) and the Arabic name. Report:
- model_codes: every model number, article or item code printed on the product, box or label (e.g. "YX-816",
  "Model:816", "KC3009"), copied as printed without the word "Model". Not barcodes, prices, dates, phone numbers,
  voltages, capacities or sizes. Empty if none is readable.
- brand: the brand printed on the product or box, or null.
- name_en: a short standard English name for WHAT the product is, 3-7 words, generic and consistent, the way a
  catalogue would name it (e.g. "handheld UV bed mite vacuum cleaner", "electric oil-filled radiator heater 13 fin").
  Describe the product, not the box or the photo. Two photos of the same product must get the same name.
- category_en: one or two words (e.g. "home cleaning", "kitchen appliance", "car accessory").
- specs: the key size, capacity, count or power if known (e.g. "13 fins 2500W", "10 L", "set of 3"), or null.
- packaging_photo: true if the photo mainly shows boxes or packaging rather than the product itself.
- season: the season or occasion the product is mainly bought for in Iraq: winter, summer, ramadan, eid_fitr,
  eid_adha, muharram, arbaeen, christmas_new_year, valentines, mothers_day, back_to_school, or none.
- season_strict: true only if people hardly buy it outside that season or occasion (e.g. Christmas tree or
  decorations, Ramadan lantern, Eid gift box, oil or gas heater, air cooler, Ashura flag, school bag set).
  false for things that sell all year but peak in a season (blanket, fan, perfume gift set, mug). false if none.
  General decorative lights (LED string, curtain, rope, fairy or waterfall lights) are used all year in Iraq for
  weddings, Ramadan, Eid and home decoration: season none, not strict, unless the product itself is clearly
  Christmas-shaped (tree, Santa, reindeer, snowman, Christmas ornaments).
- buyer_intent: who wants this product, for items used by or with children. In Iraq, toys that a child begs for
  are often ordered from a parent's phone and refused at the door, while things parents choose are kept.
  "parent_need": a parent buys it for the child's safety, care, health, sleep, feeding, learning or physical
    development (baby gear, protective gear, educational or developmental items).
  "gift_toy": a toy a parent or relative picks as a present or for play at home (kids' cameras, play tents,
    scooters and bikes, musical toys, craft and creative kits, plush toys).
  "kid_impulse": a toy a child sees in an ad and wants right away, mostly boys' action toys: any toy vehicle
    (remote-control, stunt, die-cast model or ride-on), video-game devices and consoles, toy guns and weapons,
    toy drones, fighting or action toys.
  "prank_party": prank, challenge, dare or party game items meant to shock or trick people.
  "not_kids": anything else, including hobby, game or decor items mainly bought by adults.`;

const SCHEMA = {
  type: "object", additionalProperties: false,
  required: ["model_codes", "brand", "name_en", "category_en", "specs", "packaging_photo", "season", "season_strict",
    "buyer_intent"],
  properties: {
    model_codes: { type: "array", items: { type: "string" } },
    brand: { anyOf: [{ type: "string" }, { type: "null" }] },
    name_en: { type: "string" },
    category_en: { type: "string" },
    specs: { anyOf: [{ type: "string" }, { type: "null" }] },
    packaging_photo: { type: "boolean" },
    season: { type: "string", enum: ["winter", "summer", "ramadan", "eid_fitr", "eid_adha", "muharram", "arbaeen",
      "christmas_new_year", "valentines", "mothers_day", "back_to_school", "none"] },
    season_strict: { type: "boolean" },
    buyer_intent: { type: "string", enum: ["not_kids", "parent_need", "gift_toy", "kid_impulse", "prank_party"] },
  },
};

// "YX-816" -> ["YX816", "816"]: full code plus its digit core (3+ digits), so "Model:816" and "YX-816" meet.
function modelKeys(codes: string[]): string[] {
  const keys = new Set<string>();
  for (const c of codes) {
    const full = c.toUpperCase().replace(/^MODEL\s*[:.]?\s*/, "").replace(/[^A-Z0-9]/g, "");
    if (full.length >= 3 && !/^\d{1,2}$/.test(full)) keys.add(full);
    for (const d of full.match(/\d{3,}/g) ?? []) if (!/^(110|220|230|240|1000|2000|1500|2500|3000)$/.test(d)) keys.add(d);
  }
  return [...keys];
}

// iPhone photos arrive as HEIC/HEIF, which the recognition API and Claude can't read (first seen 20 Dec 2026,
// SUG-18503/18505). Supabase Storage converts them to JPEG on the fly through its render endpoint.
function aiImageUrl(url: string): string {
  if (!url || !/\.(heic|heif)(\?|$)/i.test(url) || !url.includes("/storage/v1/object/public/")) return url;
  return url.split("?")[0].replace("/storage/v1/object/public/", "/storage/v1/render/image/public/") + "?width=1600&quality=80";
}

// Send the photo by URL (no download or base64 here, which runs out of edge-function CPU on large photos).
function imageBlock(url: string) {
  return { type: "image" as const, source: { type: "url" as const, url: aiImageUrl(url) } };
}

async function identify(client: Anthropic, model: string, r: any) {
  const content: any[] = [imageBlock(r.image_url)];
  content.push({ type: "text", text: `Arabic name: ${r.name ?? ""}\nPrice: ${r.price ?? "unknown"} IQD` });
  const resp: any = await client.messages.create({
    model, max_tokens: 2000, system: SYSTEM,
    output_config: { effort: "low", format: { type: "json_schema", schema: SCHEMA } },
    messages: [{ role: "user", content }],
  } as any);
  if (resp.stop_reason === "refusal") throw new Error("refused");
  const out = resp.content.find((b: any) => b.type === "text")?.text;
  if (!out) throw new Error(`no answer (${resp.stop_reason})`);
  const j = JSON.parse(out);
  // Names are compared in the database (pg_trgm); an in-function embedding model ran out of edge CPU.
  return { ...j, model_keys: modelKeys(j.model_codes ?? []), in_tokens: resp.usage?.input_tokens, out_tokens: resp.usage?.output_tokens };
}

Deno.serve(async (req) => {
  const db = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!,
    { auth: { persistSession: false } });
  const { data: ok } = await db.rpc("review_scorer_secret_ok", { p: req.headers.get("x-scorer-secret") ?? "" });
  if (ok !== true) return new Response("not allowed", { status: 401 });
  const { data: st } = await db.from("settings").select("key,value").like("key", "identity_%");
  const cfg = Object.fromEntries((st ?? []).map((s: any) => [s.key, s.value]));
  const body = await req.json().catch(() => ({}));
  if (cfg.identity_enabled !== "true" && !body.force) return Response.json({ skipped: "disabled" });
  const apiKey = Deno.env.get("ANTHROPIC_API_KEY");
  if (!apiKey) return Response.json({ skipped: "no ANTHROPIC_API_KEY secret" });
  const model = cfg.identity_model || "claude-haiku-5-5";
  const batch = Math.min(Number(body.limit || cfg.identity_batch || 24), 60);

  // body.refs (SUG ticket ids or app FIDs) re-reads those products now; otherwise the next ones from the queue.
  const { data: rows, error } = Array.isArray(body.refs) && body.refs.length
    ? await db.rpc("identity_for_refs", { refs: body.refs.slice(0, 60) })
    : await db.rpc("identity_pending", { max_rows: batch });
  if (error) return Response.json({ error: error.message }, { status: 500 });
  const queue = [...(rows ?? [])];
  if (!queue.length) return Response.json({ done: 0 });
  const client = new Anthropic({ apiKey, maxRetries: 6 }); // the API org allows few parallel calls: back off and retry on 429
  const saved: any[] = [];
  let failed = 0;
  await Promise.all(Array.from({ length: 4 }, async () => {
    for (let r = queue.shift(); r; r = queue.shift()) {
      const base = { kind: r.kind, ref: r.ref, suggestion_id: r.suggestion_id ?? "", model };
      try { saved.push({ ...base, ...(await identify(client, model, r)) }); }
      catch (e) { failed++; saved.push({ ...base, error: String((e as Error).message ?? e).slice(0, 200) }); }
    }
  }));
  const { error: e2 } = await db.rpc("identity_save", { rows: saved });
  if (e2) return Response.json({ error: e2.message }, { status: 500 });
  return Response.json({ model, done: saved.length - failed, failed });
});
