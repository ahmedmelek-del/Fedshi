// price-gate: runs the market price check (pricing-check -> Price Seeker API) for suggestions the Supply Gate queued
// in gate_price_queue (they passed Layer 1 and the season rule). Starts checks within the daily cap
// (settings.gate_price_daily_cap, ~$0.30 each), polls running ones, and saves the result; the gate then applies it.
// Called every 5 minutes by pg_cron (job "price-gate-5m") with the x-scorer-secret header.
import { createClient } from "npm:@supabase/supabase-js@2";

const URL = Deno.env.get("SUPABASE_URL")!;
const SERVICE = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!;

async function pricing(body: Record<string, unknown>) {
  const r = await fetch(`${URL}/functions/v1/pricing-check`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${SERVICE}`, apikey: SERVICE },
    body: JSON.stringify(body),
  });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(`pricing-check ${r.status}: ${JSON.stringify(j).slice(0, 200)}`);
  return j as any;
}

Deno.serve(async (req) => {
  const db = createClient(URL, SERVICE, { auth: { persistSession: false } });
  const { data: ok } = await db.rpc("review_scorer_secret_ok", { p: req.headers.get("x-scorer-secret") ?? "" });
  if (ok !== true) return new Response("not allowed", { status: 401 });
  const body = await req.json().catch(() => ({}));
  // Test mode: start or poll one check for one ticket, to see whether the Price Seeker returns data. Saves nothing
  // to the gate queue (the check itself is saved by pricing-check as usual and costs one paid run on "start").
  if (typeof body.test_ticket === "string" && /^SUG-\d+$/.test(body.test_ticket)) {
    const r = await pricing({ action: body.test_action === "start" ? "start" : "poll", item_code: body.test_ticket,
      trigger: "manual" });
    const res = r.result ?? {};
    return Response.json({ check: r.check ? { status: r.check.status, error: r.check.error ?? null } : null,
      started: r.started ?? null, cached: r.cached ?? null, skipped_cap: r.skipped_cap ?? null,
      result_keys: Object.keys(res).slice(0, 40), market_rows: Array.isArray(res.market) ? res.market.length : null,
      action: res.action ?? null });
  }
  const { data: en } = await db.from("settings").select("value").eq("key", "gate_price_enabled").maybeSingle();
  if (en?.value !== "true") return Response.json({ skipped: "disabled" });

  const { data: work, error } = await db.rpc("gate_price_work", { p_max: 8 });
  if (error) return Response.json({ error: error.message }, { status: 500 });
  const out: Record<string, string> = {};
  for (const w of work ?? []) {
    try {
      if (w.step === "skip_cap") {
        await db.rpc("gate_price_save", { p_suggestion: w.suggestion_id, p_status: "skipped_cap", p_paid: false, p_error: null });
        out[w.ticket] = "skipped_cap";
      } else if (w.step === "start") {
        const r = await pricing({ action: "start", item_code: w.ticket, trigger: "auto_new_sug" });
        if (r.cached && r.result) {            // a saved result already exists: free
          await db.rpc("gate_price_save", { p_suggestion: w.suggestion_id, p_status: "ready", p_paid: false, p_error: null });
          out[w.ticket] = "cached";
        } else if (r.skipped_cap) {           // pricing-check's own daily cap
          await db.rpc("gate_price_save", { p_suggestion: w.suggestion_id, p_status: "skipped_cap", p_paid: false, p_error: r.check?.error ?? null });
          out[w.ticket] = "skipped_cap";
        } else {
          await db.rpc("gate_price_save", { p_suggestion: w.suggestion_id, p_status: "started", p_paid: !!r.started, p_error: null });
          out[w.ticket] = r.started ? "started" : "inflight";
        }
      } else if (w.step === "poll") {
        const r = await pricing({ action: "poll", item_code: w.ticket });
        const st = r.check?.status;
        if (st === "ready" && r.result) {
          await db.rpc("gate_price_save", { p_suggestion: w.suggestion_id, p_status: "ready", p_paid: null, p_error: null });
          out[w.ticket] = "ready";
        } else if (st === "failed") {
          await db.rpc("gate_price_save", { p_suggestion: w.suggestion_id, p_status: "failed", p_paid: null, p_error: r.check?.error ?? "failed" });
          out[w.ticket] = "failed";
        } else out[w.ticket] = "waiting";
      }
    } catch (e) {
      const msg = String((e as Error).message ?? e).slice(0, 300);
      if (w.step === "start") await db.rpc("gate_price_save", { p_suggestion: w.suggestion_id, p_status: "failed", p_paid: false, p_error: msg });
      out[w.ticket] = "error: " + msg;
    }
  }
  return Response.json({ done: Object.keys(out).length, items: out });
});
