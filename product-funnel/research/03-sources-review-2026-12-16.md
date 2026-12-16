# Sources review, 16 Dec 2026

Why: Ahmed says recent items are not good dropshipping items, too common in Iraq, cheap or no wow, with wrong photos, and too many and too similar.

## What the data shows
From `migration/source-report.md` (export of the old review page), counting only Ahmed's own decisions:

| | 1–7 Dec | 8–14 Dec | 10–16 Dec |
|---|---:|---:|---:|
| Items shown | 259 | 228 | 220 |
| Request rate | 15% | 12% | 8% |

- **AdSpyre (UAE, Saudi):** 163 cards in the last 7 days, 0 requested, 41 skipped and 122 never touched. They bypassed the filter ("always pass", 10 Dec). The cards carried the judge's own words, e.g. "tea strainers sell everywhere in Iraq, low value (would skip)", and were still auto-requested.
- **Amazon best sellers and new releases (US, UAE, Saudi):** 0–8% over the month (UAE new releases did better some weeks). They are generic shop products, not dropshipping products.
- **Better:** US Facebook ads 41% in week 1 (15–17% since), watched stores' new tests 29–50%, Instagram shops 2 of 3, Gulf seasonal Quran/Islamic gadgets 4 of 11, look-alikes of requested items 1 of 2.
- **TikTok Shop:** 3 of 3 ghost tests won, but almost no cards lately (2 in a week): the EchoTik/Apify keys were the bottleneck.
- Almost no skip has a reason button tapped (1 of 352 in December), so the run can't learn why. A reason tap on skips would make the next review much sharper.
- Test crawl in the new account (16 Dec): 8,290 items, 84% from Amazon lists; after the hard rules 3,291 remain, 2,084 of them Amazon.

## Changes made today
1. Quality floor raised: `wow` 4+, `mass` and `open` 3+ (was 3+ for all three). Wow and open both at 4+ passed 0 of 987 items in the test run.
2. AdSpyre items go through the normal filter and floor.
3. Amazon new-release and best-seller lists removed from the crawl. Amazon UAE/Saudi stays for Gulf seasonal searches and look-alikes.
4. No per-source quotas; the floor alone decides.
5. The Fedshi environment has open web access again, so every watched and Instagram store loads.

## New sources to add next (researched today, not yet built)
Ranked. Most need the Apify token on the Fedshi environment. Actor names and prices come from Apify listings and are not yet tested.

1. **Instagram hashtag shop discovery:** `apify/instagram-hashtag-scraper` on Arabic COD hashtags (#الدفع_عند_الاستلام, #منتجات_مفيدة, #متجر_الكتروني). It finds new Gulf and Iraq Instagram shops automatically, which is Ahmed's best source (his own finds: 89% requested). New Shopify shops go into `meta/shops`. About $2 per 1,000 posts.
2. **TikTok Arabic "useful products" videos:** `clockworks/tiktok-hashtag-scraper` on #منتجات_مفيدة, #مشتريات_علي_اكسبريس, #ترند_العراق, #tiktokmademebuyit. Early trend signal plus a demo video for each product. The judge drops non-products. About $2–4 per 1,000 videos.
3. **Meta Ad Library via Apify for Iraq, Saudi and UAE:** e.g. `curious_coder/facebook-ads-library-scraper`, searched with Arabic COD words. Ads running long or in many copies are proven. It automates what AdSpyre gives by hand and feeds the Iraq saturation list. Test that the country filter works first.
4. **AliExpress Affiliate API, hot products:** `aliexpress.affiliate.hotproduct.query` with ship_to_country=IQ. It is free and has clean listing photos and prices, which fixes the AliExpress rate limit behind wrong or missing photos. Ahmed would sign up for AliExpress Portals; approval takes a few days.
5. **New Gulf Shopify stores:** `shoplist/shopify-store-leads` or `byusuklu/shopify-store-auditor` filtered to SA, AE and KW, to grow the watch list. Maintenance of these actors is unverified.

Not recommended: Reddit (API approval, US taste), Google Trends (searches, not products), Noon best sellers (same weakness as Amazon), Temu (bot checks), Kickstarter (copies take months to appear).

Cost: roughly $10–20 a month of Apify for all five at daily volume, above the free $5.
