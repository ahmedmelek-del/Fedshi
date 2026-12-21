# Supply Gate monitoring (17 Dec 2026)

Why: on 16 Dec 21:50 the gate stopped for ~13h. A hold with a newer reason (season / price / weak sales) broke the
`buyer_suggestions_gate_reason_chk` constraint (it allowed only 3 reasons) and the whole batch rolled back every run.

Fixes
- `buyer_suggestions_gate_reason_chk` now accepts every `suggestion_rejection_reason` value.
- `run_suggestion_gate` runs each suggestion in its own sub-transaction; an error is logged to `gate_errors`
  and the gate moves on to the next suggestion.

Health checks: `select * from gate_health();` (empty = all good). Cron `gate-health-15m` writes open problems to
`gate_health_alerts` (opened_at / last_seen_at / resolved_at; `notified_at` reserved for Slack alerts).
- job:<name> — a gate/scoring/identity/price/photo job has not succeeded for its limit (gate: 30 min)
- suggestions_stuck — pending, in scope, undecided 4h after being raised
- gate_errors — per-suggestion errors in the last hour
- holds_overdue — held past hold time + 1h and not rejected
- recognition_down — working hours, new inputs but no photo fingerprints for 3h
- scoring_behind — 3+ suggestions without an AI score after 1h
- price_check_empty — last 5 price checks all empty or failed

## Missing photo fingerprints (fixed 17 Dec 2026)

**Root cause:** when the recognition API can't single out a product it returns one `full_image` object (whole-photo
CLIP + DINO) with no score. `process-input`'s best-object pick (`reduce(..., null)` with `o.score > (b?.score || 0)`)
drops it, saves `image_embeddings` as `completed` with empty vectors, and the input never gets a fingerprint.
About 10% of inputs a day (108 in 10 days), e.g. SUG-18262 (same item as AFRQV) passed the gate unchecked.

**Fix in place:**
- `repair-input-fingerprints` (cron `repair-input-fingerprints-5m`) retries those photos with the same API and keeps the
  `full_image` fallback; writes only into empty `image_embeddings` rows, then runs `sync_inputs_vectors`.
  Tracking: `input_fingerprint_repairs`. Settings `input_fp_repair_*`.
- `embed-stocked-photos` has the same fix.
- One-line fix for the owner of `process-input`: start the reduce from `result.objects[0]` and compare `(obj.score ?? 0)`.

**New health checks** (`gate_health()`): `recognition_not_processing` (critical: no recognition row 30 min after an
input arrives), `fingerprint_missing` (no fingerprint 45 min after arriving, critical at 5+), and the repair job itself.

**Matcher:** `match_pending()` now reserves one extra candidate slot for the closest stocked app product by name
(>= `match_app_slot_min_sim`, 0.5), because SUG-18262's real match AFRQV ranked 4th.

## Scoring v1.4 (17 Dec 2026): category, delivery rejection and kids' toys

- **Data part (25%)** now uses `cat_win_rate`: the product type's ghost-test pass rate shrunk toward its parent
  category (time-split backtest AUC 0.568, vs 0.553 product type alone and 0.559 category alone). Weakest:
  Home & Kitchen Tools ~22%, Kitchen Appliances ~25%; strongest: Car Accessories ~43%, Electronics ~41%.
- **Delivery-rejection penalty** (Ahmed: high rejection lowers the score): from `review_cat_rates()` (app orders and
  rejections per FC parent category, via `fed_app_link_best`): 0 points at 22% rejection up to -10 at 34%+.
- **Kids' items:** the identity reader tags `buyer_intent` (`parent_need`, `gift_toy`, `kid_impulse`, `prank_party`,
  `not_kids`). On 89 kids/toy app products with 15+ orders: prank 44% rejected, kid impulse 37%, not kids 23%,
  parent need 20%, gift toy 19%. Penalty: prank -15, kid impulse -12, parent need / gift toy 0 (replaces the
  category penalty for tagged kids' items). The tag definitions were tuned on these same products; recheck on new data.
- Simulated on 277 v1.3 scores: 74 change by one tier (51 down, 23 up).

## Same-function "already in app" hold (17 Dec 2026)

- Why: SUG-18297 (Marshaall extension reel, 3,700 IQD) passed although AFRCH (OTTO extension reel, 64 in stock) is on the app.
  Photo match was 0.55 and the matcher judged them "different product" (other brand), so nothing fired.
- Rule (Ahmed): "already in the App" means the same function, unless the new item is a clear upgrade; a much cheaper
  version is held too, for review.
- How: `match-suggestions` now also answers `same_job` and `clear_upgrade` for each pair (Sonnet confirms app pairs).
  `gate_inapp_match(ref)` returns a stocked app candidate (stock above `gate_l1_min_stock`) that is same / variant /
  unsure, or same_job and not clear_upgrade. The gate (Layer 1b) waits up to `gate_wait_for_match_minutes` (30) for
  the matcher, then holds 12 h with reason `already_in_app` and a note naming the app product and the price difference.
- Off switch: `match_inapp_hold_enabled = false`.

## Price check paused (17 Dec 2026)

- All 32 checks on 17 Dec came back empty and used the whole daily cap by 13:45, so Ahmed paused it:
  `gate_price_enabled = false`. Suggestions now skip Layer 2 and pass on Layer 1 / season rules alone.
- Health check fixes: `price_check_empty` ignores `skipped_cap` rows (they had hidden the problem) and only
  alerts while the price check is enabled.
- To resume after the Price Seeker is fixed: set `gate_price_enabled = true`.

## Matcher cost cut (19 Dec 2026)

- Measured cost was ~$1.55/day (~$46/month): Sonnet re-checked about half of all pairs.
- Now Sonnet re-checks only: app products (they can hold) when Haiku isn't sure they're different or says they do
  the same job; past suggestions only when Haiku says variant or unsure. Haiku's "same" on past suggestions agreed
  with Sonnet 93% of the time (81 of 87), so those are no longer re-checked.
- On the last 48 h of pairs this would have cut Sonnet calls from 189 to 102: about $0.70/day (~$21/month) for the
  matcher, ~$24/month for everything.

## iPhone HEIC photos (20 Dec 2026)

- SUG-18503 and SUG-18505 (both from one buyer, 20 Dec) were uploaded as .heic. The recognition API answered
  "external preprocess-embed service returned status 500" and Claude rejected the file format, so they had no
  fingerprint, no identity and no AI score, and the gate kept waiting (banner: fingerprint_missing).
- Fix: score-suggestions, extract-identity, match-suggestions and repair-input-fingerprints send HEIC/HEIF photos
  through Supabase Storage's render endpoint (`/storage/v1/render/image/public/...?width=1600&quality=80`), which
  returns a JPEG. The stored photo is unchanged.
- Not fixed here: process-input (recognition team) still sends the raw HEIC on the first try; the repair job fills
  it within ~5 minutes. Best fix at the source: convert to JPEG when the photo is uploaded.

## Matcher app slot uses photo too (20 Dec 2026)

- SUG-18507 = AFRFR (54 in stock) passed: photo 0.66 but name similarity 0.21, and two older suggestions took both
  photo slots, so AFRFR was never compared.
- `match_pending` reserved app slot now takes the closest stocked app product by name (>= match_app_slot_min_sim)
  OR by photo (0.5-0.79), whichever is closer. Same single slot, so at most one extra pair per suggestion.
- In the 7 days before the fix this gap affected 34 passed suggestions (~5 a day); Ahmed chose not to re-check them.

## Restock review hold (20 Dec 2026)

- SUG-18513 = AFR9M (bed mite vacuum, passed its ghost test, 134 orders in its first month) passed the gate because
  AFR9M was down to 8 in stock and the in-app rule only counts stock above 15.
- Ahmed's rule: when the matcher says a suggestion is the SAME product as an app product with stock <= 15
  (gate_l1_min_stock), hold it as `resourcing_review` with no auto-reject ("restock?"), like auto-raised resourcing
  requests. Function `gate_restock_match(ref)`; gate Layer 1c; switch `gate_restock_hold_enabled`.
- The matcher's reserved app slot now considers app products at any stock level (it was stock > 15 only).
- "Does the same job" with low stock still passes, as before.

## Price Seeker check (20 Dec 2026)

- price-gate has a one-ticket test mode: POST {"test_ticket":"SUG-...","test_action":"start"|"poll"} with the
  x-scorer-secret header. "start" costs one paid check (~$0.30); keep polling until status is ready (~5 minutes).
- Test on SUG-18513: ready in 5 minutes with 66 market rows from 28 sellers (12 exact), median 34,000 IQD,
  action LOWER_WHOLESALE. The Price Seeker returns data again.

## Price check back on, tiers A and B only (20 Dec 2026)

- `gate_price_enabled = true`, `gate_price_tiers = A,B` (Ahmed: evaluate first, then decide whether to spend more).
  C and D suggestions skip the paid check and are decided on Layer 1 / season / matcher rules alone.
- Volume: A+B were 199 of 442 passed suggestions in the 7 days before (~28/day, ~$8/day at $0.30), within the
  daily cap of 32. Price problems still only hold (`gate_price_block_enabled = false`).
- To widen: set `gate_price_tiers` to e.g. `A,B,C`.

## Price Seeker health checks (20 Dec 2026)

- `price_check_empty` now only looks at checks finished in the last 24 hours (it was showing old 17 Dec results).
- New `price_check_slow`: 3+ checks in 24 h took longer than the 2-hour wait.
- New `price_check_stuck`: a check started 3+ hours ago and never finished.
- All three only run while `gate_price_enabled = true`. The `price-gate-5m` job is also watched for failures.

## Recognition outage, 20-21 Dec 2026, and wait-during-outage rule

- Item Identification API returned 503 ("failure to get a peer from the ring-balancer") from 20 Dec 21:42 to 21 Dec ~09:57 Baghdad. 30 suggestions passed unchecked after the 3-hour wait. Banner was red from 22:30.
- Re-check after recovery: 7 of the 30 would have been held as duplicates (SUG-18568, 18596, 18597, 18598, 18599, 18600, 18601). Not changed.
- New rule: while a critical `recognition_down` or `fingerprint_missing` alert is open, the gate keeps waiting for the fingerprint (up to 24 hours) instead of passing unchecked after 3 hours. Function `gate_recognition_outage()`, setting `gate_wait_during_outage` (true).
- Sent to Mohammad: the 503 outage, Gemini 429 quota on `generate-input-description`, Vertex token mint 400 in `process-input`.

## Price check: loss hold, reuse, priority (21 Dec 2026)

- `gate_price_decide`: a CHECK result (similar-only matches) is held when `reseller_profit_rec` < -`gate_price_check_loss_iqd` (10000). Note says to check if our item differs or the cost is wrong.
- Reuse: before paying, `gate_price_reuse_code(ticket)` looks for a matcher 'same' earlier suggestion with a non-empty check in the last `gate_price_reuse_days` (30). The queue row is written ready, `paid=false`, `facts.reused_from`. Reused rows don't count toward the daily cap.
- `gate_price_work` starts queued checks by AI score (highest first), so A items get the budget first when the cap is tight.
- Views: `gate_price_results` (one row per check, incl. reused_from) and `gate_price_sellers` (Iraqi sellers with Ad Library links).
