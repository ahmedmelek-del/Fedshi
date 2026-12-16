// withdraw-ghost-test-product (RRH): the Commercial Platform calls this when Ahmed withdraws a suggestion the
// Supply Gate passed by mistake. It removes the product from the reseller catalog.
// - Not reserved: status 'rejected' + is_available false (gone from the catalog).
// - Reserved by a reseller: is_available false only, status untouched, so the running test keeps working;
//   the withdrawal is written to last_decision* so it can be handled by hand.
// Auth: x-sync-secret must equal FC_SYNC_SECRET (same secret as receive-ghost-test).
import { createClient } from "https://esm.sh/@supabase/supabase-js@2";

const json = (b: unknown, status = 200) =>
  new Response(JSON.stringify(b), { status, headers: { "Content-Type": "application/json" } });

Deno.serve(async (req) => {
  if (req.method !== "POST") return json({ error: "method_not_allowed" }, 405);
  const expected = Deno.env.get("FC_SYNC_SECRET");
  if (!expected || req.headers.get("x-sync-secret") !== expected) return json({ error: "unauthorized" }, 401);

  let body: any;
  try { body = await req.json(); } catch { return json({ error: "invalid_json" }, 400); }
  const ghostTestId = String(body?.ghost_test_id ?? "").trim();
  const ref = String(body?.ref ?? "").trim();
  const reason = String(body?.reason ?? "withdrawn").slice(0, 200);
  const note = body?.note ? String(body.note).slice(0, 2000) : null;
  if (!ghostTestId && !ref) return json({ error: "ghost_test_id_or_ref_required" }, 400);

  const db = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!);
  let product: any = null;
  if (ghostTestId) {
    const { data } = await db.from("products").select("id, status, reserved_by, is_available")
      .eq("ghost_test_uuid", ghostTestId).maybeSingle();
    product = data;
  }
  if (!product && ref) {
    const { data } = await db.from("products").select("id, status, reserved_by, is_available")
      .eq("ref", ref).order("created_at", { ascending: false }).limit(1).maybeSingle();
    product = data;
  }
  if (!product) return json({ ok: true, result: "not_found" });

  const reserved = !!product.reserved_by;
  const patch: Record<string, unknown> = {
    is_available: false,
    last_decision: "rejected",
    last_decision_reason: `withdrawn_by_supply: ${reason}`,
    last_decision_note: note,
    last_decision_at: new Date().toISOString(),
  };
  if (!reserved) patch.status = "rejected";
  const { error } = await db.from("products").update(patch).eq("id", product.id);
  if (error) return json({ error: "update_failed", detail: error.message }, 500);

  return json({ ok: true, result: reserved ? "flagged_reserved" : "removed", product_id: product.id,
    reserved_by: product.reserved_by ?? null, previous_status: product.status });
});
