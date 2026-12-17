# My Suggestions: buyer view upgrade (17 Dec 2026)

Item Flow Tracker (Lovable project `c3adcd3d-bf6a-483c-96f2-ceacbb2a6d44`, page `src/pages/MySuggestions.tsx`).
Built in a Lovable draft; nothing goes live until Ahmed accepts the draft.

## Ahmed's choices
- Buyers see the score, tier and plain reasons, the three judge marks (novelty, wow, video) and a
  "How scoring works" panel. No raw signals (win rates, rejection rates, penalty numbers per item).
- Gate holds and rejections: status and reason only. No matched app product, ticket, photo, match % or price note.
- "New PRs" = purchase requests (`purchase_orders`) raised from the buyer's own suggestions.
- Numbers and date filter work like the Dashboard (same presets, Baghdad days, custom range).

## Data (read only, no database changes)
- Suggestions: `buyer_suggestions` where `submitted_by = me`.
- Score: `review_scores` (one row per suggestion: score, tier, judge, reasons, flags, angles). Local suggestions only.
- Gate: `buyer_suggestions.gate_status` / `gate_reason` / `gate_hold_until`.
- PRs: `purchase_orders.input_id` → `inputs.source_record_id` = suggestion id (same join as the Dashboard).
- Ghost tests: `ghost_tests.suggestion_ticket_id` = suggestion id.

## The Lovable prompt
See `MY_SUGGESTIONS_LOVABLE_PROMPT.md` (sent as-is).

## Database lock: buyers see only their own data (applied 17 Dec 2026)
Migration `buyer_own_data_rls` (source: `supabase/buyer_own_data_rls.sql`, rollback at the end of that file).
Before it, any logged-in buyer could read all suggestions, scores and PRs through the API and edit any suggestion.
For users whose only role is `buyer` (all 20 buyers today), restrictive RLS policies now allow:
- `buyer_suggestions`: read and edit own rows only.
- `inputs`: own inputs plus account-manager request inputs (Market Check needs them); edit own only.
- `review_scores`, `ghost_tests`, `ghost_test_reseller_results`, `suggestion_gate_events`, `buyer_suggestion_status_log`: own suggestions only.
- `purchase_orders`, `po_status_timestamps`: PRs on own suggestions only; no creating or changing PRs, tests or PR dates.
Everyone else (admin, reviewer, supervisor, account manager), edge functions and the gate jobs are unchanged.
Checked as a real buyer: 5,885 own suggestions visible, 0 of other buyers; 499 own scores of 1,518; 348 own PRs of 1,101;
Market Check's 1,070 request rows still visible; submitting and editing own suggestions works; editing others' changes 0 rows.
Admin, reviewer and account manager counts unchanged. Queries stay fast (20-130 ms).
Not covered: on a buyer's own suggestion row the gate match fields (gate_note, matched product) are still readable through
the API, although the page no longer shows them.
