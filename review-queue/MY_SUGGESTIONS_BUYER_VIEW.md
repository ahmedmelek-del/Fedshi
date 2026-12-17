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
