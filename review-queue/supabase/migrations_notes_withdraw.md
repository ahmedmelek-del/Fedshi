# Withdraw a wrong pass (16 Dec 2026)

- CP table `suggestion_withdrawals`: one row per withdrawal with Ahmed's feedback (`missed_check`, `match_ref`, `note`)
  and a snapshot of what the gate saw (`gate_snapshot`: gate decision, AI score, identity read, price check).
- CP function `withdraw_passed_suggestion(...)` (service role only): cancels the ghost test unless finished,
  rejects the suggestion (`terminal_reason = withdrawn_<action>`), closes the review_queue row, logs a `withdrawn` gate event.
- CP edge function `withdraw-suggestion` (JWT): runs the above, then calls RRH.
- RRH edge function `withdraw-ghost-test-product` (x-sync-secret = FC_SYNC_SECRET): not reserved → status rejected +
  is_available false; reserved → is_available false only, test keeps running, `last_decision_reason = withdrawn_by_supply: …`.
- View `withdrawal_lessons`: what the gate keeps missing. Mark a case handled with `reviewed_at` + `fix_note`.
