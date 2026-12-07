# Supply engine agents

Four agents feed one pipeline. Each is a brief that a scheduled Claude run follows. They write through the
`intl_agent_*` functions only (`python3 agents/intl_rpc.py <function> <payload>`), with the same run token as the
daily scout. They never change a stage past a human gate.

| Agent | Runs | Reads | Writes | Brief |
| --- | --- | --- | --- | --- |
| Lane scout (one per lane, 20 lanes) | daily | `intl_agent_lanes` (quota, rules, keywords, recent titles) | `intl_agent_add_intake` | [lane-scout.md](lane-scout.md) |
| China sourcer | daily, after the scouts | `intl_agent_next_to_source` | `intl_agent_add_offers`. The best offer that clears the gate is queued for test approval. | [china-sourcer.md](china-sourcer.md) |
| Test monitor | daily, 10:00 Baghdad | `intl_agent_running_tests`, Meta Ads spend, Fedshi orders | `intl_agent_test_day`, `intl_agent_test_outcome`, `intl_agent_run_verdicts` | [test-monitor.md](test-monitor.md) |
| PR builder | weekly (Sunday) | `intl_pr_ready` | A proposed list for Ahmed. After his OK: `intl_raise_pr`, then the sheet from `intl_pr_sheet`. | [pr-builder.md](pr-builder.md) |

## Flow

```
lane scouts ─► intl_intake ─► china sourcer ─► intl_offers (priced per lane)
                (lane rules,                      │ best offer clears 3-4x
                 dedupe)                          ▼
                                   intl_pipeline: awaiting_test_approval ── Ahmed approves (gate 1) ──► testing
                                                                                                         │ daily: Meta spend + orders
                                                                                                         ▼
                                   PR list (intl_pr_ready) ◄── passed ◄── verdict (suggested; person confirms)
                                          │ Ahmed picks (gate 2a)
                                          ▼
                                   intl_raise_pr ─► quote_requested ─► partner quote ─► Ahmed approves (gate 2) ─► PO
```

Proven items (local graduates, current winners) enter at `passed` and use the same PR list.

## Lanes: category × shipping type

There are 20 lanes, seeded in `migrations/002`. The lane id is `<category>:<shipping>`, e.g. `electronics:air_battery` or `furniture:sea`.
`intl_lane_criteria` shows each lane's effective test criteria. A lane's `criteria` JSON overrides any number in
`intl_settings` for that lane only. Example:

```sql
update intl_lanes set criteria = criteria || '{"air_pass_orders": 12}' where id = 'car:air';
```

What differs by lane today:

- **Protocol by shipping type.**
  - Air lanes: 3 days, $20/day, pass at 10 orders with CPO ≤ T, max min(10T, $60).
  - Sea lanes: 3-day screen (7 orders by $60) plus 4-day confirm; pass at 15 orders on 5 of 7 days with no fading; max min(15T, $280).
- **Freight by class.** Air normal 16,500/kg, battery 20,000/kg, medical 26,000/kg; sea 500,000/CBM. Freight goes into the landed cost, the price gate and T.
- **Delivery rate by category.** 1 − the category's 30-day rejection rate. For example, car 0.61, medical 0.63, tools 0.78. A lower delivery rate means a lower T, so high-rejection lanes must win on a cheaper CPO.
- **Rejection check after a pass.** The test's own orders may be rejected at most 1.25× the lane's rate, judged once 8 orders have resolved. Above that, the item is flagged `rejection_high` on the PR list.
- **Intake rules.**
  - Air: max 1 kg billed (0.8 kg for battery); no liquids, sprays, powders or magnets.
  - Sea: max 0.03 CBM a unit (0.25 for furniture).

## Switches

- `auto_apply_verdicts` (0): the monitor only suggests pass or stop. Set it to 1 to let verdicts move items automatically.
- `cny_per_usd` (7.10) and `cn_fob_uplift` (10%): turn 1688 prices into an FOB estimate. Check both against the partner's first quotes.
