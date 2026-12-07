# Trend radar (ahead of the market)

Lane scouts find what already sells in Iraq. The radar finds what will: products that are taking off in China, the US
or the Gulf, but that few or no Iraqi sellers carry yet. It is not limited to Fedshi's categories. If a find fits a
lane it goes to that lane; if not, it goes to `open:air` or `open:sea`. A run of open-lane finds in the same new area
is the signal to add a new expansion lane.

## Where to look (lead markets, earliest first)

| Source | Why it leads | How |
| --- | --- | --- |
| **Douyin** best-seller and hot lists | China's social commerce; sellers report it runs months ahead of TikTok and Amazon (a vendor claim, so check it against our own results) | Douyin hot lists, Douyin analytics scraper (Apify), Chinese trend articles |
| **1688 hot rankings** (热销榜, 新品榜) | What Chinese resellers are buying in bulk right now | Apify 1688 actor, sorted by sales |
| **TikTok Shop US / SEA** | Sales speed before ads saturate | FastMoss or Kalodata, about $30–50 a month; **subscription needed** |
| **Amazon Movers & Shakers** | Biggest 24-hour rank gains | amazon.com/gp/movers-and-shakers |
| **Gulf ads** (SA, AE, KW, JO) | Same buyers, about 1–3 months ahead of Iraq | Meta Ad Library: advertisers who started in the last 30 days, with several ad variants running |

## Keep a find when

- **Proven in a lead market:** rising sales or more and more advertisers, not just one viral video.
- **Not yet crowded in Iraq:** search the Iraqi Meta Ad Library and Iraqi stores, and record `iraq_sellers`.
  - `not_in_iraq` = 0 sellers.
  - `early_iraq` = 1–3 sellers.
  - `crowded_iraq` = more.
- **Fits Iraq:** climate (heat, power cuts, dust), family homes, and nothing illegal or culturally off.
  Power-cut and heat products are a standing theme.
- **Fits a shipping type:**
  - Air: up to 1.9 kg billed (0.8 kg with a battery).
  - Sea: up to 0.09 CBM a unit, or 0.25 for bulky, high-value lanes.
  - Bulky, high-value items are welcome by sea.

## Submit

Call `intl_agent_add_intake` with the lane that fits, or `open:air` / `open:sea`. Always add these fields:

```json
{"source": "douyin", "source_url": "…", "title_en": "…", "title_ar": "…", "image_url": "…",
 "market_stage": "not_in_iraq", "lead_markets": ["CN", "SA"], "iraq_sellers": 0,
 "competitor_price_iqd": null, "signal": {"douyin_rank": 12, "sales_30d": 48000, "gulf_advertisers": 3},
 "est_kg": 0.7, "est_dims_cm": [25, 15, 10], "score": 72, "why": "…"}
```

Leave `competitor_price_iqd` empty when nobody sells it in Iraq. The test then runs at the rule-based test price
(3–4× landed), and the test result is the proof.

Finds marked `not_in_iraq` get +15 sourcing priority (`ahead_bonus`); `early_iraq` finds get +7.5.
