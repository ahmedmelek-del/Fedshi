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
