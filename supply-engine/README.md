# International Supply Engine

Runs the China partner plan ("International Supply Engine — China partner (sea + air)", 29 Nov 2026):
every item we may ship with the partner, from any funnel, goes through one pipeline in Commercial Flow (Supabase)
with the same pricing, testing and sizing rules.

## Stages

```
candidate → gate_failed
          → awaiting_test_approval (human gate 1) → testing → test_failed
                                                            → passed
proven items (local graduates, current winners) ──────────→ passed
passed → quote_requested → awaiting_quote_approval (human gate 2) → quote_rejected
                                                                  → po_raised → in_transit → selling → cleared
```
Every stage change is logged in `intl_stage_log` (who, why, when).

## What is here

| Path | What |
| --- | --- |
| `migrations/001_intl_pipeline.sql` | Tables (`intl_settings`, `intl_lanes`, `intl_pipeline`, `intl_stage_log`, `intl_quotes`, `intl_tests`, `intl_test_days`) and the rule functions (lane-aware) |
| `migrations/002_lanes_intake_offers.sql` | 20 lanes (category × shipping type), agent intake, China offers priced per lane, test approval and verdict flow, PR list (`intl_pr_ready`), partner sheet (`intl_pr_sheet`), agent RPCs |
| `agents/` | Briefs for the lane scouts, China sourcer, test monitor and PR builder, and the RPC client they share |
| `tests/` | Local Postgres tests for every rule and the end-to-end flow (`bash tests/run.sh`) |
| `rescreen.py` | Runs a partner request sheet through the rules and writes a decision per line plus seed rows |
| `data/pr-2026-12-06.csv` | The 38-line request sent to the partner on 6 Dec (FOB China, planned PO ~Feb 2027) |

## Rule functions (all numbers live in `intl_settings`)

| Function | Plan step |
| --- | --- |
| `intl_freight_iqd(mode, kg, cbm, class, dims)` | Freight per unit: air per billed kg (normal / battery / medical), sea per CBM |
| `intl_landed_iqd(fob, freight, mode)` | FOB × 1,600 × 1.05 + freight; sea without CBM falls back to FOB × 1,600 × 1.50 |
| `intl_test_price(landed)` | max(3 × landed, (landed + 10K reseller profit) ÷ 0.70), rounded up to 1,000 |
| `intl_target_fob(price, freight, mode)` | Highest FOB that keeps 3–4× at the price that sold |
| `intl_price_gate(...)` | All of the above as one record for a candidate |
| `intl_profit_iqd`, `intl_t_usd` | Net profit per order and T (max cost per order) |
| `intl_test_verdict(mode, T, days)` / `(test_id)` | Daily keep / stop / pass with the reason and the next day's budget, for the air (3-day) and sea (3 + 4 day) protocols |
| `intl_daily_speed`, `intl_size(mode, speed, fob, qty)` | Quantity = speed × window to day 150, rounded to 100; flags lines under $3K and quantities past day 150 / 180 |
| `intl_markdown(days_since_landing, ...)` | Markdown step: full → −15% → 2× landed → floor |

## Running the tests

```bash
apt-get install -y postgresql && service postgresql start
bash supply-engine/tests/run.sh
```

## Assumptions to replace

- `scale_daily_spend_usd` (60): planned daily ad spend after landing, used to size tested items. Not in the plan yet.
- Sea landed uses the 1.50 factor until each item has weight and CBM (the partner quote sheet asks for carton size and weight).
- Customer price = today's retail price in the assortment export; items with no sales in 30 days are "confirm speed",
  because stock-outs hide demand until the daily FIFO snapshot exists.
