// verify-pair: Claude looks at two listings side by side (photos, names, model codes, prices) and says whether
// they are the same product. Used on the few candidates found by identity matching, before the Supply Gate acts.
// POST { pairs: [{ a_ref, b_ref, how_found }], model? } with the x-scorer-secret header. Each ref is a SUG ticket
// id or an app product FID. Results go to public.product_pair_checks (one row per pair, never re-checked).
import Anthropic from "npm:@anthropic-ai/sdk";
import { createClient } from "npm:@supabase/supabase-js@2";

const SYSTEM = `You compare two product listings for Fedshi, an Iraqi e-commerce company, to stop the same product being
tested or bought twice. Each listing has a photo (sometimes only the box or a pile of stock), an Arabic name, an AI-read
model code and a price. Decide whether they are the same product:
- same: the same physical product a customer would receive, even if photographed differently, in a different box
  design, or by a different seller, and even if the names differ.
- variant: the same base product but a different size, capacity, colour set, pack count or model version.
- different: different products, even if they are the same kind of item (two different heaters are different).
- unsure: the photos don't show enough to tell.
Give a confidence from 0 to 100 and one short English reason naming what decided it.`;

const SCHEMA = {
  type: "object", additionalProperties: false, required: ["verdict", "confidence", "reason"],
  properties: {
    verdict: { type: "string", enum: ["same", "variant", "different", "unsure"] },
    confidence: { type: "integer" },
    reason: { type: "string" },
  },
};

Deno.serve(async (req) => {
  const db = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!,
    { auth: { persistSession: false } });
  const { data: ok } = await db.rpc("review_scorer_secret_ok", { p: req.headers.get("x-scorer-secret") ?? "" });
  if (ok !== true) return new Response("not allowed", { status: 401 });
  const apiKey = Deno.env.get("ANTHROPIC_API_KEY");
  if (!apiKey) return Response.json({ skipped: "no ANTHROPIC_API_KEY secret" });
  const body = await req.json().catch(() => ({}));
  const { data: st } = await db.from("settings").select("value").eq("key", "pair_check_model").maybeSingle();
  const model = body.model || st?.value || "claude-haiku-5-5";
  const pairs: any[] = (body.pairs ?? []).slice(0, 12);
  if (!pairs.length) return Response.json({ checked: 0 });
  const client = new Anthropic({ apiKey, maxRetries: 6 }); // the API org allows few parallel calls: back off and retry on 429

  async function side(ref: string) {
    const [{ data: img }, { data: idn }] = await Promise.all([
      db.rpc("pair_image", { p_ref: ref }),
      db.from("product_identity").select("model_codes,brand,name_en,specs").eq("ref", ref).maybeSingle(),
    ]);
    const r = (img ?? [])[0] ?? {};
    const { data: price } = ref.startsWith("SUG-")
      ? await db.from("buyer_suggestions").select("sourcing_price").eq("ticket_id", ref).maybeSingle()
      : { data: null };
    return { url: r.image_url, text: [`Arabic name: ${r.name ?? ""}`,
      `Model code: ${(idn?.model_codes ?? []).join(", ") || "none read"}`, `Brand: ${idn?.brand ?? "unknown"}`,
      `Specs: ${idn?.specs ?? "unknown"}`, `Price: ${price?.sourcing_price ?? "unknown"} IQD`].join("\n") };
  }

  const out: any[] = [];
  const queue = [...pairs];
  await Promise.all(Array.from({ length: 2 }, async () => {
    for (let p = queue.shift(); p; p = queue.shift()) {
      const row: any = { a_ref: p.a_ref, b_ref: p.b_ref, how_found: p.how_found ?? null, model };
      try {
        const [a, b] = await Promise.all([side(p.a_ref), side(p.b_ref)]);
        if (!a.url || !b.url) throw new Error("missing photo");
        const resp: any = await client.messages.create({
          model, max_tokens: 3000, system: SYSTEM,
          output_config: { effort: "low", format: { type: "json_schema", schema: SCHEMA } },
          messages: [{ role: "user", content: [
            { type: "text", text: "Listing A" }, { type: "image", source: { type: "url", url: a.url } },
            { type: "text", text: a.text },
            { type: "text", text: "Listing B" }, { type: "image", source: { type: "url", url: b.url } },
            { type: "text", text: b.text },
          ] }],
        } as any);
        if (resp.stop_reason === "refusal") throw new Error("refused");
        const t = resp.content.find((x: any) => x.type === "text")?.text;
        if (!t) throw new Error(`no answer (${resp.stop_reason})`);
        Object.assign(row, JSON.parse(t), { in_tokens: resp.usage?.input_tokens, out_tokens: resp.usage?.output_tokens });
      } catch (e) { row.error = String((e as Error).message ?? e).slice(0, 200); }
      out.push(row);
    }
  }));
  // Results from different models are kept apart by suffixing the model to b_ref when asked (for A/B tests).
  if (body.tag_model) for (const r of out) r.b_ref = `${r.b_ref}|${model}`;
  const { error } = await db.rpc("pair_checks_save", { rows: out });
  if (error) return Response.json({ error: error.message }, { status: 500 });
  return Response.json({ model, checked: out.filter((r) => !r.error).length, failed: out.filter((r) => r.error).length });
});
