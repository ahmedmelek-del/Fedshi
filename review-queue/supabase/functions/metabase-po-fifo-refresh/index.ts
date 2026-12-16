// Supabase Edge Function: metabase-po-fifo-refresh
// Pulls Metabase card 4485 (purchase_orders_item with FIFO progress rate) as CSV
// and refreshes public.po_item_fifo_progress.
//
// 2026-12-16: columns are now read by NAME, not by position. Card 4485 started returning
// its columns in a different order (and "PONumber" twice), which made the old
// position-based guard refuse every run. The guard still stops the refresh if any
// required column is missing, so the table is never blanked or mis-filled.

import { createClient } from "jsr:@supabase/supabase-js@2";
import { parse } from "jsr:@std/csv@1/parse";

const METABASE_BASE = "https://metabase.tools.ice.global";
const CARD_ID = 4485;
const CHUNK = 1000;

// CSV column name -> table column, and how to read it.
const COLUMNS: [string, string, "txt" | "num"][] = [
  ["PONumber", "po_number", "txt"],
  ["TrimmedPONumber", "trimmed_po_number", "txt"],
  ["POFID", "po_fid", "txt"],
  ["ProductName", "product_name", "txt"],
  ["TotalPOAmount", "total_po_amount", "num"],
  ["FID", "fid", "txt"],
  ["EarliestPOFIDDate", "earliest_pofid_date", "txt"],
  ["BalanceBeforePO", "balance_before_po", "num"],
  ["TotalDeductionsAfterPO", "total_deductions_after_po", "num"],
  ["ReturnedAfterPO", "returned_after_po", "num"],
  ["ConsumedFromThisPO", "consumed_from_this_po", "num"],
  ["SoldFromThisPO", "sold_from_this_po", "num"],
  ["RemainingFromThisPO", "remaining_from_this_po", "num"],
  ["FIFOProgressRate", "fifo_progress_rate", "num"],
  ["Defective Units", "defective_units", "num"],
  ["First Target", "first_target", "txt"],
  ["Second Target", "second_target", "txt"],
  ["Credit Noted Units", "credit_noted_units", "num"],
  ["Account Manager", "account_manager", "txt"],
  ["supply source", "supply_source", "txt"],
  ["purchase_price", "purchase_price", "num"],
  ["PR_Number", "pr_number", "txt"],
  ["Kanban_Status", "kanban_status", "txt"],
];

const txt = (v: string | undefined) => (v === undefined || v === "" ? null : v);
const num = (v: string | undefined) => (v === undefined || v === "" ? null : Number(v));

Deno.serve(async (_req) => {
  try {
    const metabaseKey = Deno.env.get("METABASE_API_KEY");
    if (!metabaseKey) return json({ error: "METABASE_API_KEY not set" }, 500);

    const res = await fetch(`${METABASE_BASE}/api/card/${CARD_ID}/query/csv`, {
      method: "POST",
      headers: { "x-api-key": metabaseKey },
    });
    if (!res.ok) return json({ error: `Metabase returned ${res.status}`, body: await res.text() }, 502);

    const rows = parse(await res.text()) as string[][];
    if (rows.length === 0) return json({ error: "empty CSV" }, 502);

    // Find each column by name (first occurrence wins if a name is repeated).
    const header = rows[0].map((h) => h.trim());
    const pos: Record<string, number> = {};
    header.forEach((h, i) => { if (!(h in pos)) pos[h] = i; });
    const missing = COLUMNS.map(([c]) => c).filter((c) => !(c in pos));
    if (missing.length) return json({ error: "CSV missing columns", missing, actual: header }, 500);

    // Repeated names: report whether the copies ever disagree, so the card owner can check.
    const dupes = header.filter((h, i) => header.indexOf(h) !== i);
    const data = rows.slice(1);
    if (data.length === 0) return json({ error: "0 data rows; refusing to blank the table" }, 500);
    const dupeDiffs: Record<string, number> = {};
    for (const d of new Set(dupes)) {
      const idx = header.map((h, i) => (h === d ? i : -1)).filter((i) => i >= 0);
      dupeDiffs[d] = data.filter((r) => idx.some((i) => (r[i] ?? "") !== (r[idx[0]] ?? ""))).length;
    }

    const records = data.map((r) => {
      const o: Record<string, unknown> = {};
      for (const [c, col, kind] of COLUMNS) o[col] = kind === "num" ? num(r[pos[c]]) : txt(r[pos[c]]);
      return o;
    });

    const admin = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!);
    const del = await admin.from("po_item_fifo_progress").delete().gte("id", 0);
    if (del.error) return json({ error: "delete failed", detail: del.error }, 500);

    let inserted = 0;
    for (let i = 0; i < records.length; i += CHUNK) {
      const batch = records.slice(i, i + CHUNK);
      const ins = await admin.from("po_item_fifo_progress").insert(batch);
      if (ins.error) return json({ error: "insert failed", at_row: i, detail: ins.error, inserted }, 500);
      inserted += batch.length;
    }
    return json({ ok: true, inserted, repeated_columns: dupeDiffs });
  } catch (e) {
    return json({ error: String(e) }, 500);
  }
});

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}
