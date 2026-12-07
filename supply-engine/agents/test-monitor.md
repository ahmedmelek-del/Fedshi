# Test monitor

Every morning it loads yesterday's numbers for every running test and gets each test's verdict under its lane's criteria.
It tells the tester what to do today.

## Steps

1. Get the running tests:
   ```bash
   python3 supply-engine/agents/intl_rpc.py intl_agent_running_tests '{}' /tmp/tests.json
   ```
   Each test has `meta_campaign_ids`, `started_on`, `t_usd` and its lane.

2. **Spend.** Use the Meta Ads connector to get daily spend in USD per campaign in `meta_campaign_ids`, from `started_on` to
   yesterday. Use `ads_get_ad_entities` with insights by day. Add up all of a test's campaigns for each day.

3. **Orders.** Count Fedshi orders placed for the item each day. Count placed orders, not delivered ones; the
   delivery rate is already in T.
   - **Source to confirm with Ahmed:** the Metabase orders export for the item's FID.
   - Until that is wired, use Meta purchase conversions for the campaigns and send `_source: "meta_conversions"`, so the gap
     is visible.

4. Load each day (safe to re-send; the same day is overwritten):
   ```bash
   python3 supply-engine/agents/intl_rpc.py intl_agent_test_day '{"_test_id": "…", "_day": "2026-12-08", "_spend_usd": 19.6, "_orders": 3, "_source": "fedshi"}'
   ```

5. Verdicts:
   ```bash
   python3 supply-engine/agents/intl_rpc.py intl_agent_run_verdicts '{}' /tmp/verdicts.json
   ```
   Each verdict says `keep`, `stop` or `pass`, with the reason, CPO, net ROAS, max spend and `next_budget_usd`.
   While `auto_apply_verdicts` is 0, pass and stop are suggestions: Ahmed or the tester confirms them on the board.

6. When a passed test's orders have resolved (8+ delivered or rejected), load the outcome for the rejection check:
   ```bash
   python3 supply-engine/agents/intl_rpc.py intl_agent_test_outcome '{"_test_id": "…", "_delivered": 9, "_rejected": 3}'
   ```

## Message to testers

Send one short line per test:

> **IN-3F2A91C0 Mini projector (electronics, air)**, day 2: $40 spent, 7 orders, CPO $5.71 vs T $7.44.
> Keep: set $20 today.

Show stops and passes first.
