// metabase-assortment-refresh: copies Metabase question #4216 into public.metabase_assortment_export (hourly cron).
// v2 (15 Dec 2026): bulk upserts in chunks (the question now returns ~5,000 products instead of ~1,100) and
// stores sales_start_date and media_keys. orders_first_30_days_of_afs can be NULL (never measured).
import postgres from "npm:postgres@3.4.4";

const SUPABASE_DB_URL = Deno.env.get("SUPABASE_DB_URL");
const METABASE_URL = Deno.env.get("METABASE_URL");
const METABASE_API_KEY = Deno.env.get("METABASE_API_KEY");

if (!SUPABASE_DB_URL) throw new Error("SUPABASE_DB_URL is required");
if (!METABASE_URL) throw new Error("METABASE_URL is required");
if (!METABASE_API_KEY) throw new Error("METABASE_API_KEY is required");

const sql = postgres(SUPABASE_DB_URL, { max: 1, prepare: true, idle_timeout: 20, connect_timeout: 10 });

const CARD_ID = 4216;
const CHUNK = 500;

function toInt(value: unknown): number | null {
  if (value === null || value === undefined || value === "") return null;
  const n = Number(value);
  return Number.isFinite(n) ? Math.trunc(n) : null;
}
function toNum(value: unknown): number | null {
  if (value === null || value === undefined || value === "") return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}
function toText(value: unknown): string | null {
  if (value === null || value === undefined) return null;
  const s = String(value).trim();
  return s.length ? s : null;
}
function toTimestamp(value: unknown): string | null {
  if (!value) return null;
  const d = new Date(String(value));
  return Number.isNaN(d.getTime()) ? null : d.toISOString();
}
// Normalised JSON text (stored in a text column).
function toJsonText(value: unknown): string | null {
  if (value === null || value === undefined || value === "") return null;
  try { return JSON.stringify(typeof value === "string" ? JSON.parse(value) : value); } catch { return null; }
}
function getField(row: Record<string, unknown>, keys: string[]): unknown {
  for (const key of keys) if (Object.prototype.hasOwnProperty.call(row, key)) return row[key];
  return null;
}

Deno.serve(async () => {
  try {
    const endpoint = `${METABASE_URL.replace(/\/$/, "")}/api/card/${CARD_ID}/query/json`;
    const mbRes = await fetch(endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/json", "x-api-key": METABASE_API_KEY },
      body: JSON.stringify({ parameters: [] }),
    });
    if (!mbRes.ok) {
      const body = await mbRes.text();
      return Response.json({ error: "Metabase request failed", status: mbRes.status, body }, { status: 502 });
    }
    const payload = await mbRes.json();
    const rows = Array.isArray(payload) ? (payload as Record<string, unknown>[]) : [];

    const seen = new Set<string>();
    const records = [];
    for (const row of rows) {
      const product_fid = toText(getField(row, ["product_fid"]));
      if (!product_fid || seen.has(product_fid)) continue;
      seen.add(product_fid);
      records.push({
        product_fid,
        product_name: toText(getField(row, ["product_name"])),
        sku: toText(getField(row, ["SKU", "sku"])),
        product_creation_date: toTimestamp(getField(row, ["product_creation_date", "product_creation"])),
        main_image_link: toText(getField(row, ["main_image_link"])),
        media_keys: toJsonText(getField(row, ["media_keys"])),
        sourcing_price: toNum(getField(row, ["sourcing_price"])),
        wholesale_price: toNum(getField(row, ["wholesale_price"])),
        minimum_price: toNum(getField(row, ["minimum_price"])),
        lifetime_orders: toInt(getField(row, ["lifetime_orders"])),
        orders_first_30_days_of_afs: toInt(getField(row, ["orders_first_30_days_of_afs"])),
        sales_start_date: toTimestamp(getField(row, ["sales_start_date"])),
        supplier_code: toText(getField(row, ["supplier_code"])),
        buyer: toText(getField(row, ["buyer"])),
        current_inventory: toInt(getField(row, ["current_inventory"])),
      });
    }

    const cols = ["product_fid", "product_name", "sku", "product_creation_date", "main_image_link", "media_keys", "sourcing_price",
      "wholesale_price", "minimum_price", "lifetime_orders", "orders_first_30_days_of_afs", "sales_start_date",
      "supplier_code", "buyer", "current_inventory"] as const;

    await sql.begin(async (tx) => {
      for (let i = 0; i < records.length; i += CHUNK) {
        const chunk = records.slice(i, i + CHUNK);
        await tx`
          insert into public.metabase_assortment_export ${tx(chunk, ...cols)}
          on conflict (product_fid) do update set
            product_name = excluded.product_name,
            sku = excluded.sku,
            product_creation_date = excluded.product_creation_date,
            main_image_link = excluded.main_image_link,
            media_keys = excluded.media_keys,
            sourcing_price = excluded.sourcing_price,
            wholesale_price = excluded.wholesale_price,
            minimum_price = excluded.minimum_price,
            lifetime_orders = excluded.lifetime_orders,
            orders_first_30_days_of_afs = excluded.orders_first_30_days_of_afs,
            sales_start_date = excluded.sales_start_date,
            supplier_code = excluded.supplier_code,
            buyer = excluded.buyer,
            current_inventory = excluded.current_inventory,
            refreshed_at = now()`;
      }
    });

    return Response.json({ ok: true, card_id: CARD_ID, rows_received: rows.length, rows_upserted: records.length });
  } catch (error) {
    return Response.json({ error: error instanceof Error ? error.message : String(error) }, { status: 500 });
  }
});
