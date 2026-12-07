# Lane scout

Finds products for one lane (category × shipping type) that are already selling to people like Fedshi's customers.
One run covers one lane, or several lanes in turn. Lanes that are furthest under their weekly quota go first.

## Start

1. Fetch the run token (same steps as `product-funnel/poc/DAILY_RUN.md`, step 0). Never print it.
2. Get the lanes:
   ```bash
   python3 supply-engine/agents/intl_rpc.py intl_agent_lanes '{}' /tmp/lanes.json
   ```
   For each lane you get the quota, what was added this week, `intake_rules`, `seeds` (English and Chinese keywords,
   sources) and `recent_titles`. Never resubmit something already in `recent_titles`.

## Find

For each lane, look for products that match its category and fit its shipping type:

- **Meta Ad Library** (Meta Ads connector, `ads_library_search`): ads in Iraq, Saudi Arabia, UAE, Jordan and Egypt.
  The best signal is the same product run by several advertisers, or one ad running 14 days or more.
- **TikTok and Instagram**: Arabic product videos with real comments asking for the price or how to order.
- **Competitor stores** in Iraq and the Gulf: product pages and their prices.
- **Amazon / AliExpress best sellers** in the category: only as support for the signals above.

Fit the shipping type:

- **Air lanes:** small and light. Respect `max_kg`: 1.9 kg billed, or 0.8 kg with a battery. Billed weight counts packed size, L×W×H ÷ 5000.
  - Battery lanes: built-in lithium only.
  - Normal air: nothing with a battery, liquid, spray, powder or magnet.
- **Sea lanes:** steady, non-seasonal demand that lasts the whole selling window, under `max_cbm_unit` a unit: 0.09 CBM, or 0.25 in bulky lanes.
  Bulky, heavy and high-value items belong here.

Skip:

- anything Fedshi already sells well (check the catalogue);
- kids' toys that aren't clearly trending;
- cosmetics and regulated items;
- sized clothing;
- anything that only fits one device model.

Also record how far each find has reached Iraq: `market_stage` (`not_in_iraq`, `early_iraq` or `crowded_iraq`) and `iraq_sellers`.
Finds that are early in Iraq are sourced first. For finds from outside Iraq, see [trend-radar.md](trend-radar.md).

## Submit

One call per lane:

```bash
python3 supply-engine/agents/intl_rpc.py intl_agent_add_intake rows.json
```

`rows.json` looks like this:

```json
{"_lane": "kitchen_tools:air", "_agent": "scout-kitchen_tools-air", "_rows": [
  {"source": "meta_ad_library", "source_url": "https://www.facebook.com/ads/library/?id=...",
   "title_en": "Electric vegetable chopper, 4 blades", "title_ar": "...", "image_url": "https://...",
   "competitor_price_iqd": 30000, "signal": {"advertisers": 4, "longest_days": 26, "countries": ["IQ", "SA"]},
   "est_kg": 0.6, "est_dims_cm": [18, 12, 12], "score": 78,
   "why": "4 Iraqi pages running it for 3+ weeks at 30K; solves prep time; easy demo video"}]}
```

- `competitor_price_iqd` is what it sells for in Iraq. If you only see a Gulf price, convert it and say so in `why`.
  This is the price the gate tests against, so leave it empty rather than guess.
- `score` is 0–100: demand proof 40, fit for Iraq 25, ease of showing it in a video 20, margin room 15.
- The function tells you how many rows were added, duplicates, and rows rejected by the lane rules. Report those counts.
