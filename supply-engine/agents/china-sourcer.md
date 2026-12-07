# China sourcer

Turns each intake row into priced China suggestions. The database prices every offer for its lane (FOB → freight →
landed → test price vs. the Iraqi price). It also queues the best offer that clears 3–4× for Ahmed's test approval.

## Start

```bash
python3 supply-engine/agents/intl_rpc.py intl_agent_next_to_source '{"_limit": 20}' /tmp/to_source.json
```

This returns up to 20 rows, highest score first. Each one is marked `sourcing` so the next run doesn't pick it up again.

## Find offers (3–5 per row)

1. **1688 image search first**, using the intake image, then Chinese keywords. 1688 is the factory price; the partner
   buys there. 1688 and Alibaba block plain page fetches (captcha). Use the Apify 1688 actor; any of the
   actors below works:
   - `scrapewise/alibaba-1688-scraper`: image search, price tiers, weight.
   - `zen-studio/1688-wholesale-scraper`.

   **Setup needed:** this has to be added to the Apify connector at mcp.apify.com before runs can call it.
2. **Alibaba.com or Made-in-China** when 1688 has nothing close. These quote USD; put the price in `unit_price_usd`.
3. Prefer, in order:
   - the same product (same shape, function and accessories);
   - factories over traders;
   - 3+ years on the platform;
   - high 30-day sales and repurchase rate;
   - MOQ ≤ 500.

## Fill each offer

- `unit_price_cny`: the tier price at 100–500 units, not the 1–2 unit price.
- `unit_kg`, `dims_cm`: packed weight and size from the listing specs. If missing, estimate and say so in the title.
  Freight depends on them.
- `match_score` (0–1): how sure you are it is the same product as the intake row. Compare the photos.
  - 0.9: same product.
  - 0.7: same function, different look.
  - Below 0.6: the gate rejects it.

## Submit (one call per intake row)

```bash
python3 supply-engine/agents/intl_rpc.py intl_agent_add_offers offers.json
```

```json
{"_intake_id": "…", "_offers": [
  {"source": "1688", "offer_url": "https://detail.1688.com/offer/….html", "offer_ref": "…", "title": "…",
   "image_url": "https://…", "supplier": "…", "supplier_years": 6, "supplier_rating": 4.8, "is_factory": true,
   "price_tiers": [{"min_qty": 2, "cny": 28}, {"min_qty": 200, "cny": 24.5}], "unit_price_cny": 24.5, "moq": 2,
   "unit_kg": 0.45, "dims_cm": [20, 12, 10], "sold_30d": 3400, "repurchase_rate": 0.31, "match_score": 0.9}]}
```

The reply lists each offer's estimated FOB, whether it clears the gate, and why. It also gives the pipeline id if one was queued.

**Report:**
- the rows sourced;
- the rows queued for test approval;
- the rows with no workable offer, and the gate's reason. The most common is "FOB too high for this price".
