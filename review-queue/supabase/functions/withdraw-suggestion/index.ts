// withdraw-suggestion (Commercial Platform): Ahmed withdraws a suggestion the Supply Gate passed by mistake,
// from the Review Queue Passed tab. Cancels the ghost test, rejects the suggestion, saves his feedback
// (what the gate missed) in suggestion_withdrawals, then removes the product from RRH.
// Called from Item Flow Tracker with the signed-in user's JWT (verify_jwt on).
import { createClient } from "https://esm.sh/@supabase/supabase-js@2";

const cors = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "authorization, x-client-info, apikey, content-type",
};
const json = (b: unknown, status = 200) =>
  new Response(JSON.stringify(b), { status, headers: { ...cors, "Content-Type": "application/json" } });

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response(null, { headers: cors });
  const url = Deno.env.get("SUPABASE_URL")!;
  const service = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!;
  const admin = createClient(url, service);

  const token = (req.headers.get("Authorization") ?? "").replace(/^Bearer\s+/i, "");
  const { data: u } = await admin.auth.getUser(token);
  if (!u?.user) return json({ error: "sign in required" }, 401);

  let b: any;
  try { b = await req.json(); } catch { return json({ error: "invalid_json" }, 400); }
  if (!b?.suggestion_id || !b?.reason) return json({ error: "suggestion_id and reason are required" }, 400);

  const { data: w, error } = await admin.rpc("withdraw_passed_suggestion", {
    p_suggestion: b.suggestion_id,
    p_action: b.action === "cancel" ? "cancel" : "reject",
    p_reason: b.reason,
    p_missed_check: b.missed_check ?? null,
    p_match_ref: b.match_ref ?? null,
    p_note: b.note ?? null,
    p_user: u.user.id,
  });
  if (error) return json({ error: error.message }, 400);

  // Remove from RRH (only if it was pushed there)
  let rrh: any = { result: "skipped" };
  if (w?.pushed_to_rrh) {
    try {
      const r = await fetch(`${Deno.env.get("RRH_SUPABASE_URL")}/functions/v1/withdraw-ghost-test-product`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "x-sync-secret": Deno.env.get("RRH_SYNC_SECRET")! },
        body: JSON.stringify({ ghost_test_id: w.ghost_test_id, ref: w.ticket, reason: b.reason, note: b.note ?? null }),
      });
      rrh = await r.json().catch(() => ({ result: "failed", status: r.status }));
      if (!r.ok) rrh = { result: "failed", status: r.status, ...rrh };
    } catch (e) {
      rrh = { result: "failed", error: String(e) };
    }
  }
  await admin.rpc("withdrawal_set_rrh", { p_id: w.withdrawal_id, p_status: rrh.result ?? "failed", p_result: rrh });

  return json({ ok: true, ticket: w.ticket, ghost_test_status_before: w.ghost_test_status_before, rrh: rrh.result,
    reserved_by_reseller: rrh.result === "flagged_reserved" });
});
