Upgrade the My Suggestions page (src/pages/MySuggestions.tsx) so buyers can see how their suggestions are scored, where each one is, the new PRs on their items, and their own numbers by date. Read-only UI work: do NOT change the database, RLS, migrations, edge functions or any other page's behaviour. Admin view ("All Suggestions") keeps working; everything below also works for admins (their numbers follow the buyer filter; "All buyers" = everyone).

## 1. Date filter (same as the Dashboard)
- Move the Dashboard's date controls into a shared component, e.g. `src/components/common/DateRangeFilter.tsx`, built from the existing `DATE_PRESETS` (Today, Last 7 days, Last 30 days, This month, Last month, All time) plus the "Custom" popover with the 2-month range calendar, Clear and Apply, using the same `@/lib/baghdadTime` helpers. Use it on the Dashboard too, with identical behaviour (default "Last 30 days").
- On My Suggestions, put it at the top right of the header. Default: "Last 30 days". It filters by `buyer_suggestions.created_at` (Baghdad days, same conversion as Dashboard `queryDateRange`). It applies to the numbers (section 2), the New PRs card (section 3, by PR created_at) and the table (section 5).

## 2. "My numbers" KPI cards (for the selected dates)
A row of cards in the Dashboard style (Card, title, big number, icon, optional tooltip). Fetch only the ids and fields needed for the current buyer's suggestions in range (paged like `fetchAllRows`), not the 50-row table page.
- Suggestions raised (tooltip: local / international split).
- Passed supply gate: `gate_status = 'passed'`; tooltip: held now, auto-rejected, skipped/not checked.
- Passed review: same rule as the Dashboard (status not in received, processing, pending_review, rejected_pre_validation), with the approval rate = passed / (passed + rejected_pre_validation).
- Average AI score and tier mix: average `review_scores.score` of the scored suggestions, and a small A/B/C/D bar or chips with counts; "N not scored yet".
- Ghost tests: tests raised / passed (from `ghost_tests` where `suggestion_ticket_id` in my suggestion ids, same pass logic as the Dashboard: status test_passed or a reseller result success/completed).
- PRs raised and PRs delivered: `purchase_orders` whose `input_id` belongs to an `inputs` row with `source_record_id` = one of my suggestions in range (same join as the Dashboard's ticket-anchored PR metric); delivered = `logistics_status = 'delivered'`; tooltip shows fulfillment rate.
Tooltips explain each definition in one line.

## 3. "New PRs on your suggestions" card
Under the KPI cards. List `purchase_orders` linked to my suggestions (join above) whose `created_at` is in the selected range, newest first, max 10 with "Show all".
Each row: suggestion photo, name, ticket id, PR code (`pr_code`, else `PR-{po_display_id}`), PO number (`po_external_id` or "PO pending"), requested quantity, logistics status badge (delivered = green, cancelled_* = red, others = blue, readable label), created date. A "New" badge if created in the last 3 days. Clicking a row opens the existing InputDetailSheet for that suggestion's input. Empty state: "No PRs on your suggestions in this period."

## 4. "How scoring works" panel
A collapsible card (closed by default, remember open/closed in localStorage) or a dialog opened from a "How scoring works" button next to the page title. Plain English, short:
- Every new local suggestion gets an AI score from 0 to 100 and a tier: A (55+), B (40-54), C (28-39), D (below 28). The score helps the reviewer sort the queue; a person still decides.
- 75% comes from the AI's look at the photo, name and price:
  - Novelty (half of it): how rare the item is in ordinary Iraqi shops and pages. Items every phone, car or home shop already sells score low.
  - Wow (a quarter): does it stop the scroll or solve a clear problem?
  - Video (a quarter): how easy it is to show in a short video ad (visible demo, before/after).
- 25% comes from history: how often this product type passed ghost tests before.
- Bonuses: +10 if the same item passed a ghost test before; +8 if it already sold 20+ orders in its first month on Fedshi.
- Penalties: up to -10 for categories that customers often refuse at delivery; -15 for prank/party toys and -12 for toys a child wants from an ad.
- Tips to raise better suggestions: send a clear photo of the real product; pick items that are rare in Iraq; prefer items with a visible demo or before/after; avoid items already in the app or already suggested; avoid seasonal items when the season is ending.
- Supply gate (checks before review): a suggestion can be held or rejected when it is already in the app, duplicates a suggestion in testing, failed a previous test, its season ends too soon, or the price is too high for the market.

## 5. Table and mobile cards
- Add an "AI score" column after Status: a tier badge (A green, B blue, C amber, D grey) with the score number, e.g. "B · 47". International or not yet scored: "—" with tooltip "Not scored yet" / "International suggestions are not scored". Batch-load `review_scores` (suggestion_id, score, tier, judge, reasons, flags, angles) for the ids on the current page with `.in()`; reuse `src/lib/reviewScores.ts` (`judgeScore`, `AI_FLAG_LABELS`).
- Add an "AI tier" filter (All, A, B, C, D, Not scored) next to the status filter. Add the missing statuses `pr_raised` and `pr_delivered` to STATUS_OPTIONS.
- Add an inline stage tracker in the expanded row (and on MobileSuggestionCard): Submitted → Supply gate → Review → Ghost test → Approved to source → PR raised → Delivered. Completed steps filled, current step highlighted with the current status label and date where known (created_at, gate_checked_at, raised_ghost_testing_at, being_tested_at, ready_to_source_at, PR created_at, delivery). If rejected/expired/cancelled, mark the step where it stopped in red with the reason. Steps that were skipped (e.g. approved without ghost test) show as "skipped". Map statuses:
  - received, processing → Submitted; gate held → Supply gate (held); rejected by gate → Supply gate (rejected)
  - pending_review, in_market_check → Review; rejected_pre_validation, expired_without_validation → stopped at Review
  - approved_for_ghost_test, raised_ghost_testing, in_ghost_testing, being_tested → Ghost test; test_passed → Ghost test done; rejected_post_validation → stopped at Ghost test
  - approved_without_ghost_test, ready_to_source, sourced → Approved to source
  - pr_raised → PR raised; pr_delivered → Delivered; pr_cancelled → stopped at PR raised
- In the expanded row add a "Score" block: big tier + score, the three judge marks as 1-5 dots or small bars (Novelty, Wow, Video), the reasons list (`reviewScore.reasons`, as bullet points), the flags as small badges (labels from AI_FLAG_LABELS, plus "high_rejection_toy" = "Toy often refused at delivery" and "high_rejection_category" = "Category often refused at delivery"), and selling angles as chips. Link "How is this calculated?" to the panel in section 4.
- Gate in the expanded row: show only the gate status (Passed / Held / Auto-rejected) and the reason label, plus "Hold ends {time}" when held. Do NOT show gate_note, the matched app product, matched ticket, match photo or match score to buyers. Extend `gateReasonLabel` in src/lib/supplyGate.ts with: out_of_season "Season ends too soon", burned_price "Price too high for the market", item_lifecycle_ended_intuition "Item trend has ended", defective_quality_risk "Quality risk", not_dropshipping_intuition "Not a fit for dropshipping", bad_image_quality "Photo not clear enough", rejected_by_ai_models "Rejected by the AI check".
- If a PR exists for the suggestion, show it in the expanded row: PR code, PO number, quantity, status, date.

## 6. Quality
- Keep the 50-row pagination, search, supplier filter, re-raise and video button exactly as they are.
- Load KPI/PR data with react-query keys that include the user, buyer filter and date range; keep queries batched (`.in()` in chunks of 200) so the page stays fast.
- Mobile: KPI cards wrap two per row; New PRs as a list; the score badge and stage tracker show on MobileSuggestionCard.
- Add unit tests for the status → stage mapping and the gate reason labels.
