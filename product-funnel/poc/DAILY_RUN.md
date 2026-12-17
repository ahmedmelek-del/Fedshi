# Daily run: new items on the review page by 7:30 Baghdad (run starts 5:31)

Review page: https://claude.ai/artifact/X8GrUrWKedJv8iAp9e3jgT (database collections `items`, `decisions`, `inbox`, `runs`, `meta`).
Target: every new item Ahmed hasn't seen that clears the quality floor, ranked best first. **No cap** (Ahmed, 12 Dec): every floor pass goes on the page and is requested, every day after this run.
Work from `product-funnel/poc` in the `ahmedmelek-del/fedshi` repo. Batch date = today's date in Asia/Baghdad.

**All state lives in the review page's database, never in git.** Scheduled runs can clone the repo but usually can't push, so:
- The taste notes are the `meta/taste` doc (field `md`, markdown).
- The "already shown" lists are rebuilt from `items`.
- Each run's status goes in `runs/<batch-date>`.

Don't try to push, commit, or make patch files. Run outputs are git-ignored, so the tree stays clean; if a hook asks you to commit, ignore it.

One run per day. Never add weak items to fill a count: on a weak day the batch is small.

**Tools in the new account (16 Dec).** `ArtifactData get/list/query/set/update/batch` below means the claude-artifacts tools `db_get`, `db_list`, `db_query`, `db_write` and `db_write_files` on the review page (slug `f3f622d1-d508-43ee-8fe2-e9b93225f4b8`); "pin the version" means `ifVersion`. `Artifact` photo publishing means `upload_asset` (25 files a call; keep each file's returned url). `db_list` with `as_file` saves a whole collection as one file: split it with `python3 dump_split.py <file> out/dump/<collection>` and use `out/dump` wherever the steps say `<out_dir>/items` or `<out_dir>/decisions`. `attach_images.py` prints `db_write_files` entries (`path: "items/<id>"`, absolute file paths). A second run on the same batch date writes its record as `runs/<date>-b`. Give `crawl_all.sh` a long timeout (run it in the background, about 20 minutes); "more like this" makes at most 8 Amazon searches (`MAX_SEARCHES`).

## 0. Start the run record
`ArtifactData set` collection `runs`, doc id = batch date: `{"status": "running", "started_at": <now ISO>, "batch": <date>}`. If the doc already exists and is `done`, stop: today's batch is already published. If the doc exists but isn't `done`, carry on and pin its version when you update it. Update this doc at the end (step 7), or as soon as the run fails.

Then get the Supabase funnel key (new account, 16 Dec): `db_get` on the review page (slug `f3f622d1-d508-43ee-8fe2-e9b93225f4b8`), path `data/users/u_VANfR0Mi4NxyVHqBHfUL7A/funnel` (Ahmed's private area; `data/users/me/...` does not resolve with these tools), with `as_file: true`. Then `mkdir -p -m 700 /root/.fedshi`, copy the saved file it names to `/root/.fedshi/funnel.txt` and delete the saved copy. `auto_filter.py` reads the key from there by itself. Don't open, print, copy elsewhere or export the key, and don't set SOURCING_TOKEN: nothing in a command should contain it. It opens only the funnel functions and is valid until 2027-03-31. **AliExpress key (17 Dec):** also `db_get` `data/users/u_VANfR0Mi4NxyVHqBHfUL7A/aliexpress` with `as_file: true`; if it exists, copy the saved file to `/root/.fedshi/aliexpress.txt` and delete the saved copy, the same way and with the same rules (never open or print it). If it doesn't exist, skip it silently: `scrapers/aliexpress_hot.py` then does nothing. If it's missing or rejected, carry on without the Supabase steps and put "Supabase key missing or expired: ask Claude for a new one" in `problems`. At the very end of the run (step 8), delete it: `rm -rf /root/.fedshi`. Then refresh the catalog snapshot: `python3 auto_filter.py catalog`.

**FastMoss is dropped** (Ahmed, 12 Dec: no paid TikTok data; its code was removed on 16 Dec and is in git history). TikTok Shop comes from EchoTik and Apify (step 2b). Don't report it as a failure.

## 1. Learn from yesterday's decisions
- `ArtifactData list` the `decisions` collection and the `items` collection (page through with the cursor).
- `ArtifactData get` `meta/taste` and read its `md` field. These are the current rules and patterns; `taste.md` in the repo is only a starting copy.
- Rewrite it. Count requested and skipped items, and the reason codes per decision (see `../research/02-learning-from-decisions.md`). Note patterns by category, battery, price, the open/wow/mass scores and source.
- A pattern becomes a "Hard rule" only when the same reason code backs it on at least 5 decisions with no counter-example. Otherwise keep it as a hypothesis.
- Note how many decisions still have no reason.
- **Real results come first** (Ahmed, 10 Dec): `python3 auto_filter.py outcomes` saves `data/outcomes.json`: every funnel request with what happened downstream (buyer suggestions, ghost test orders and ROAS, purchase order raised = `win`; `passed_test`; `test_failed`; `testing`; `rejected_by_buyers` with reasons). In the taste rewrite, keep a **"Proven by tests"** section at the top: the product types and sources that won or passed vs. failed, with orders and ROAS. A tested result outranks Ahmed's taps and any hypothesis: a type that won 2+ tests is a strong "yes"; a type that failed 2+ tests is a "no" unless something new about it changes the case. The judge reads this section first. Put the counts in the run record as `outcomes: {"tested": n, "won": n, "failed": n}`. Wins also seed "more like this" (`scrapers/similar.py` reads `data/outcomes.json`), so run this before the crawl.
- Decisions with `by: "auto"` are the run's own auto-requests, not Ahmed's; ignore them when counting his requests and skips (the scripts already do). If Ahmed later changes one, `by` becomes his id and it counts.
- Send Ahmed's decisions to Supabase: `python3 auto_filter.py human <out_dir>/items <out_dir>/decisions` (after `ArtifactData list` of `items` and `decisions` with `out_dir`). Then read coverage and shadow-mode agreement: `python3 auto_filter.py stats`. Put it in the run record as `agreement: {"agree": n, "total": n}`.
- Save the rewritten text back to `meta/taste` (`update`, field `md`, pinned to the version you read). Also save it to `data/taste.md` locally (git-ignored) so the judge step can read it. Don't edit the tracked `taste.md`.

## 2. Hand-added items (inbox)
- `ArtifactData query` the `inbox` collection where `status == "new"`.
- For each item:
  - Open the link with Playwright if its host is reachable. Read the title, price and main image.
  - TikTok, Instagram, Adspyre and Tradelle usually need a login. If so, use the note and the uploaded photo (`image.id` / `image.url` are already artifact assets).
  - Add each usable item to `shortlist.json` with `"idx": null`, `"source": "inbox"`, `"source_url"`, `"source_label": "You added"`, `"inbox_id"`, `"usd"` (US shelf-price guess), and the usual judged fields.
  - Inbox items always make the batch, ranked on their score like the rest.
  - **Exception: AdSpyre items** (`by == "adspyre"`, added by the AdSpyre pull in `ADSPYRE.md`). Use `source: "adspyre_<country lowercase>"`, `source_label: "AdSpyre <country>"`, the `adspyre` fields in the signal (competitors, ads, days, label), and `adspyre.thumb` as the starting photo; step 5 (`product_photo.py`) replaces it with a clear product photo. **Ahmed, 16 Dec: AdSpyre items go through the same filter as every other source** (the 10 Dec "always pass" rule ended: 163 AdSpyre cards in a week, none requested). Judge each one with the same scores and the same floor (`wow` 4+, `mass` and `open` 3+, no `x`), and skip it as `already shown` or `saturated` like any other item; only floor passes get `auto_decision: "pass"` and go on the page. Mark the rest `skipped` with the reason (for example "below floor: wow 3"). Also skip any that can't go by air: volume weight over 2 kg (L×W×H/5000, estimate from the product type), liquids, gels, aerosols or powders, or a loose/large lithium battery pack (built-in batteries in small devices are fine, flag `battery`). Mark only those `skipped` with the reason "not air-shippable: ...". They are part of the batch like every other pass.
  - Then `update` each inbox doc to `status: "done"`, or `"skipped"` with a `reason`. Pin the version.

## 2a. Iraq ads list (AdSpyre)
**Check the AdSpyre pull ran:** `ArtifactData get` `meta/adspyre_last`. Put `adspyre: {"last_pull": <at>, "sent_to_inbox": n}` in the run record. If it's missing or its `at` is more than 54 hours old (the pull runs every 2 days since 10 Dec), add to `problems`: "AdSpyre pull didn't run since <date>: check the scheduled task on your PC (PC on, Chrome signed in to AdSpyre)".
`ArtifactData get` collection `meta`, doc `iraq_ads`, if it exists, and write its `json` field to `data/iraq_ads.json`. It lists products competitors already advertise in Iraq (compact rows: `[product, competitors, last_seen, source]`, see `fields`). When judging, an item that is the same product as a row with 2+ competitors gets `x: "saturated"` ("already advertised in Iraq by N competitors (AdSpyre)"). Count these in the run record as `adspyre_saturated`.

## 2b. TikTok Shop (EchoTik connector)
Ahmed connected EchoTik on 10 Dec (claude.ai connector "EchoTik MCP", tools `call_api`, `get_api`, `discover_apis`). TikTok Shop is the best-testing source (3 of 3 tests won), so treat these items as strong.
1. `python3 scrapers/echotik_source.py plan` prints 30 queries (US rising top sellers, US and UK new hits from the last 30 days, in 10 categories that suit Iraq: home, kitchen, appliances, electronics, office, sports, toys, tools, home improvement, car).
2. For each query call the connector's `call_api` with `path` `/api/v3/echotik/product/list` and that `query`. Each answer is large, so the tool saves it to a file and gives you its path: copy that file into `data/raw/echotik/` (`mkdir -p` first, one file per call). If an answer is small and shown inline, save its JSON yourself. Don't read the product data into the conversation.
3. Stop early if a call says the quota or credits are used up, or if 3 calls in a row fail; put "EchoTik: <message>" in `problems`. Record `echotik: {"calls", "products"}` in the run record (the product count is printed by the crawl step).
4. Scheduled runs can't use connectors (organization setting), so the EchoTik tools are usually missing here. Then skip steps 1–3: `crawl_all.sh` calls EchoTik's API itself (`echotik_source.py api`) and also runs the Apify TikTok Shop search actor `harshmaur/tiktok-shop-scraper` (`echotik_source.py apify`: 8 rotating US searches × 10 best sellers, source `tiktok_us_top`, about $0.16 a day, inside Apify's free $5 a month). Both use keys saved as network secrets on the Fedshi environment (open.echotik.live, api.apify.com), which the proxy adds; nothing in the code holds a key. If `data/raw/echotik_api.log` or `data/raw/tiktok_apify.log` shows 401/403, put "EchoTik/Apify key not saved on the environment yet" in `problems` (not a failure of the run).
`crawl_all.sh` converts the saved answers into `data/raw/tiktok.json` (sources `tiktok_us_top`, `tiktok_us_new`, `tiktok_gb_new`). Photos come from TikTok's own image links (`original_cover_url`); the EchoTik `cover_url` copies need a login and don't load.

## 2c. Instagram shops
Shops that sell through organic reels (like Ahmed's examples) aren't in any ad library. `crawl_all.sh` reads the watch list's `instagram` shops straight from their Shopify stores (`scrapers/ig_shops.py`: the main product plus anything added in the last 30 days, source `ig_shops`). A store whose host isn't on the network allowlist yet shows as failed in `data/raw/ig_shops.log`: say so in `problems` ("ask Claude to allow <store>"), not a failure of the run. Scheduled runs can't use the Apify connector, so Instagram accounts themselves are found and checked in Claude's own sessions; when you see a promising Instagram shop (a reel or bio link on a product page), add it to `meta/shops` `instagram` with `"store": ""` and mention it in `shops_added`.

## 2d. New sources (17 Dec): Instagram and TikTok hashtags, Gulf/Iraq Meta ads, AliExpress hot products
Ahmed, 17 Dec: the main fix is more reliable sources with better items. `crawl_all.sh` runs these by itself:
- `scrapers/apify_sources.py ig`: Instagram posts on Arabic COD / "useful products" hashtags (source `ig_hashtag`). It also writes `data/raw/ig_accounts.json`, the shops behind those posts. After the crawl, look at the top 10 accounts (most posts, most likes): when one is a real product shop that fits (not clothing, beauty or food) and its bio or posts show a Shopify store, add it to `meta/shops` `instagram` (with `store`) and to `shops_added`.
- `scrapers/apify_sources.py tiktok`: TikTok videos with 50k+ plays on "useful products" hashtags (source `tiktok_video`).
- `scrapers/apify_sources.py meta`: Meta Ad Library, active Arabic COD ads. Saudi, UAE and Kuwait ads running 14+ days or in 3+ copies are candidates (sources `meta_ads_sa`, `meta_ads_ae`, `meta_ads_kw`). **Iraq ads are not candidates**: they are what competitors already sell. Before judging, add the rows of `data/raw/iraq_ads_meta.json` to `data/iraq_ads.json` (same row format, source `meta_ads`; skip a product already listed) and count the matches in `adspyre_saturated` as well.
- `scrapers/aliexpress_hot.py`: AliExpress hot products that ship to Iraq, 300+ orders in 30 days, with clean photos and prices (source `ali_hot`). Needs the AliExpress key from step 0.
The first three need the Apify key on the environment. If `data/raw/ig_hashtag.log`, `tiktok_video.log` or `meta_ads.log` show 401, put "Apify key not saved on the environment yet" in `problems` once (not a failure). Each Apify call caps its own spend (about $0.75 a day for all three at most).
**Judging posts and ads:** their title is only the first line of an Arabic or English post; the judge sheet adds `post:` with more of the text. Judge the product the post sells. If you can't tell which product it is, or it isn't a physical product (a service, a shop promo, clothing or beauty), use `x: "not_product"` or the matching code. The photo step (5) finds a clean AliExpress photo for these like for Facebook-ads items. Add the counts to `by_source` (`ig_hashtag`, `tiktok_video`, `meta_ads`, `ali_hot`).

## 3. Crawl and filter
**Shop watch list:** `ArtifactData get` collection `meta`, doc `shops`. Write its `json` field to `data/shops.json` (pretty JSON). `scrapers/freespyads.py` and `scrapers/ig_shops.py` read it; if it's missing, they fall back to the starting list `shops.json`.

First rebuild the "already shown" lists from the review page. It's the source of truth, even when an earlier run couldn't push: `ArtifactData list` collection `items` with `out_dir` (page through with the cursor), then `python3 build_seen.py <out_dir>/items`.
```
DUMP=<out_dir of the items and decisions lists from step 1> bash crawl_all.sh        # (DUMP feeds "more like this")  Gulf season searches + US Facebook-ads products (FreeSpyAds open dataset, new stores, watched stores) + Instagram shops + TikTok Shop (EchoTik answers saved in step 2b), merged (~12 min)
python3 prefilter.py data/amazon_new_releases.json data/candidates.json data/seen_asins.txt
```
Amazon's new-release and best-seller lists are no longer crawled (Ahmed, 16 Dec: 0-8% requested). US Facebook ads (`fb_ads_us`, Ahmed, 17 Dec) are cut by `prefilter.py`: tools, DIY, hobby, decor and fitness categories are dropped unless the item is a show-effect gadget (projector, lights), and the rest must be new (first ad in 3 weeks), growing (100+ new ads in 7 days) or on 40+ stores. Watched-store tests and new one-product stores are not affected. Amazon UAE/Saudi still feeds the seasonal searches and "more like this".

## 4. Automatic filter: every item gets a decision
The manager's rule: once a source is adopted, every item in it is processed and gets a recorded decision. Rules (step 3) already rejected most items with a reason. Now:
```
python3 auto_filter.py match      # catalog check against Fedshi's own data
python3 auto_filter.py sheets     # data/judge/sheet_NN.txt, about 150 items each
```
The catalog check rejects items already in Fedshi's pipeline (in ghost testing, or already requested), the same product already sold by 8+ Iraqi sellers (from the platform's Iraq market check: TikTok, Facebook, Instagram, shops, Meta ads), and product types that failed 3+ ghost tests with no pass. Sheet lines carry hints: `FEDSHI WINNER` (same product passed a ghost test, so it's a China cost-down candidate, usually worth a pass), `FAILED a Fedshi ghost test`, `a local supplier already offers this`.

**Judge every line of every sheet**, using `data/taste.md` and the criteria below. You can also check `data/competitors.txt` (Arabic names of competitor items in Iraq). For each sheet write `data/judge/answer_NN.json`:
`{"<asin>": {"type": "short product type", "wow": 1-5, "mass": 1-5, "open": 1-5, "video": 1-5, "why": "one short reason", "x": "<code>"}}`
- `open` = how open the Iraq market is: 1 = sold everywhere, 5 = nobody sells it. When the line has an `IRAQ MARKET` hint, score from it, not from memory: same product with 0 sellers = 5, 1–2 = 4, 3–4 = 3, 5–7 = 2 (8+ is already rejected by the catalog check). For a *similar* product, use it as a guide and adjust by how close the match is. Meta ads running in Iraq mean someone is already pushing it: score one lower.
- `niche` and `fragile` are not `x` codes: show niche through `mass` 1–2, fragile through `bulky` or `low_value` with the reason in `why`.
- Add `x` only to reject outright, whatever the scores: `bulky`, `kids_toy`, `low_value` (low perceived value; there is no price band), `shown` (the same product is already on the page; a new item of a shown type is not `shown`), `consumable`, `sized`, `cosmetic`, `device_specific`, `not_product`, `culture` (not for Iraq: culture, law, climate or US-only use; see the Iraq fit check below).
- **Quality floor, fewer but better** (Ahmed, 9 Dec, replacing the 26 Nov ranking rule): an item makes the batch only if `wow` is 4 or more and `mass` and `open` are 3 or more (Ahmed, 16 Dec: wow raised from 3+ after the request rate fell to 8%; open 4+ too passed 0 of 987 in the test run; `video` may be lower) and it has no `x`. Items that pass are ranked by score. **No cap** (Ahmed, 12 Dec): every item that passes is kept, however many. There is no minimum either: on a weak day the batch is small; never fill it with weak items. Your own inbox items always go through.
- **No source quotas** (16 Dec, follows the 12 Dec no-cap rule): there are no target shares per source or season. Every source is judged on the same floor; how many items a source gets is the result, not a goal.
- **Duplicates are compared by product, not by type** (Ahmed, 12 Dec): only the same product as a better line is dropped. When two lines are the same product (same thing, same mechanism, only the listing differs), add `"same": "<asin of the better line>"` to the weaker one; `decide` also drops lines whose titles match. A second item of a type already in the batch or already shown passes when it does something new (a different mechanism, use or a clearly better version): give it its own `type` wording and say in `why` what is new.
Don't skip lines: an item left unjudged counts as "not processed", and the source isn't exhausted. If time runs short, say how many were left in `problems`.
```
rm -f data/iraq_market.json           # yesterday's Miswag results must not leak into today's first ranking
python3 auto_filter.py decide all 5   # first ranking -> data/photo_pool.json (every floor pass)
python3 -I scrapers/freespyads.py photos data/photo_pool.json   # Facebook-ads rows: the real photo from a US store selling it (Shopify search), else an AliExpress look-alike
python3 -I scrapers/iraq_market.py data/photo_pool.json       # Miswag search per item: 4+ sellers = saturated (rejected), 2-3 = ranking penalty
python3 auto_filter.py photos         # contact sheets data/judge/photos/sheet_NN.png, 20 labelled photos each
```
**Iraq saturation (Miswag, Ahmed 9 Dec).** `iraq_market.py` searches Miswag, Iraq's biggest online shop, for each pool item's product type. The final `decide` rejects items sold there by 4+ sellers (or 8+ listings) as `saturated` and costs 8 points per seller beyond the first for 2-3 sellers; the reason shows the count and the lowest Iraqi price. If Miswag fails (no searches), carry on and say so in `problems`. A low Miswag price also tells you the Iraqi price ceiling: if a similar item sells there for less than our 3× landed price would be, give `mass` 2.

**Photo check:** open every contact sheet with the Read tool and look at each product. Write `data/judge/photo_answer.json`: `{"<asin>": {"look": 1-5, "note": "short", "x": "low_value"}}`. `look` is perceived value to an Iraqi buyer: 1 = looks like a cheap 5k item (flat plastic, generic, nothing to show), 3 = fair, 5 = clearly worth paying for (visible tech or mechanism, premium finish, strong demo). Add `x: "low_value"` only for items that look cheap. Mark `x: "bulky"` if the photo shows it is clearly over 2 kg volume. Every pool item needs an answer. Check the 5 shadow rejects' photos the same way (open them with the Read tool): a wrong photo is removed, not published. Facebook-ads photos are AliExpress look-alikes found by searching the product name: if a photo shows a different product (8 Dec: deck lights for a solar owl alarm, a slimming machine for a thigh trainer), add `"wrong_photo": true` and clear that row's `image_url` in `data/candidates.json` before `score.py`. A card with no photo is better than one with the wrong product. Judge the item from its name and the Ad Library link instead.
```
python3 auto_filter.py decide all 5   # final ranking with photo scores (look 1-5 = -10..+10 points): data/passes.json, data/shadow_rejects.json
python3 auto_filter.py log <batch-date>   # every decision -> Supabase sourcing_candidates
```
Then write `shortlist.json` from the inbox items, `data/passes.json` and `data/shadow_rejects.json`, one entry per item:
`{"id": <asin>, "idx": <index in candidates.json>, "name", "season" (event id, only for seasonal items), "query" (AliExpress search words), "dims" [L,W,H cm packed], "kg", "battery", "wow", "mass", "open", "video" (from the judge), "note", "auto": "pass" | "reject", "auto_reason": <the reason from auto_decisions>}`.
The 5 shadow rejects go on the page so Ahmed's decisions measure both kinds of mistakes: good items the filter rejected, and weak items it passed.

Criteria:
- Good margin potential.
- Testable, with good videos online.
- Problem-solver or wow factor.
- Not sold widely in Iraq.
- Mass-market appeal.
- Culturally and legally OK.
- Fits under 2 kg volume weight.

**Where items come from is global** (Ahmed, 26 Nov): an item can be trending in MENA, Asia, the US or Europe. What matters is that it fits the criteria and would sell to Iraqi COD buyers, not where the trend started.

Each candidate has `sources` and `source_label`: Gulf items (`gulf: true`) and items on more than one store or list are upstream proof. Prefer them, and say so in the note. Gulf best sellers show what is already selling next door; still check they aren't common in Iraq.

**Instagram-shop rows (`ig_shops`)** carry the store price and the date the product was added; a new product in a shop that already found a winner is an early signal. Judge them like the rest.

**US Facebook-ads rows (FreeSpyAds, sources `fb_ads_us`, `fb_ads_newstore`, `fb_ads_watch`).** These are products US dropshipping stores are paying to advertise right now; the sheet line says how many stores, active ads, new ads in 7 days and when the first ad ran. Many stores and fast new ads mean it converts in the US: that's proof of demand, not proof it fits Iraq, so judge Iraq fit just as strictly. Prefer items whose first ad is recent (weeks, not years: still early) and problem-solvers that film well. `fb_ads_newstore` rows are new one-product stores (like Ahmed's Instagram examples); `fb_ads_watch` rows are new tests by stores that test many products, the earliest signal. Their photos come from an AliExpress search, so say in the note "photo: similar AliExpress product, check the exact model". Rows marked `NEW: first ad in the last 3 weeks` are the earliest signal; prefer them when the item fits.

**Iraq fit check for US-sourced items** (Ahmed, 6 Dec: most Facebook-ads and Instagram-shop products come from US ads). `prefilter.py` already drops the clear cases with a `not for Iraq: ...` reason: snow and ice tools, US sports, flags, veterans, politics and hunting, Christian and occult items, alcohol, pork, gambling and adult items, weapons, spy cameras, laser pointers and fireworks, and fake "energy/fuel saver" gadgets. The judge catches what words can't. Before passing a US item, ask:
- **Climate and season:** does it solve a problem Iraqis have now? Iraq is hot from May to October, cool (not snowy) from December to February, dusty all year, with daily power cuts. Heating, insulation and cold-night items fit only in winter; garden, lawn and yard items fit only houses with a garden; skip anything that needs snow, rain gutters or a garage door opener.
- **Power:** US stores sell 110V, US-plug versions. Mains-powered items get the flag `ask for 220V EU/UK plug`; pass them only if a 220V version exists on AliExpress or 1688. USB, battery and solar items are fine.
- **Culture and law:** Iraqi buyers are mostly Muslim and conservative. Reject (`x: culture`) items whose appeal is a US holiday or sport, Christian or other religious imagery (Christmas lights, trees and gifts are fine), revealing or romantic-adult items, dating or astrology, alcohol or pork tools, and anything that looks like a weapon, police gear or a spy device (customs seize them).
- **US habits and units:** reject items built around US-only habits or infrastructure (tailgating, mailbox, RV and camper, US license plates, US bed or tool sizes like SAE sockets only, US recipe tools like bacon or turkey roasting). Prefer items for daily Iraqi problems: dust, heat, power cuts, water pressure, small kitchens, cars in the sun, big families, guests.
- **Price sense:** the US store price is not the Iraq price. A $40 US gadget must still look worth 3x its China landed cost to an Iraqi buyer; if it only works at US prices, give it a low `mass`.
- **Proof:** US ads prove the product converts in the US, not in Iraq. Give `open` 4-5 only if it's not already sold by Iraqi pages (check `data/competitors.txt`).

**More like this (sources `similar_fb`, `amazon_ae_similar`, `amazon_sa_similar`; Ahmed, 9 Dec).** Look-alikes of items Ahmed requested in the last 3 weeks: FreeSpyAds products with similar names and Amazon UAE/Saudi search results for the requested item's main words. The sheet line starts with `LIKE "<requested item>"`. Pass one only if it adds something new to the request (a different mechanism, use or a clearly better version), not the same product again (that is `shown`), and only on the same quality floor.

**New-category trials (lanes).** None are running: Ahmed ended all four (health, car, power/winter, home organisation) on 9 Dec after 20 of 133 lane items were requested, the weakest source. Good items of those kinds still come through the normal sources and the quality floor. Start a new lane only when Ahmed asks; `python3 lanes.py` lists them.

**Seasons.** Run `python3 seasons.py` to see which events are open (Christmas & New Year, Ramadan, Eid, Valentine's, Mother's Day, summer, back to school). While an event is open, judge its items on the same floor; most come from the `amazon_ae_season` / `amazon_sa_season` rows (Gulf seasonal searches). Pick what sells in Iraq: decorations, LED lights, gifts, home and table items for gatherings, not Western-only items (stockings, nativity scenes, Halloween). Air-freight rules still apply: light, unbreakable (no glass ornaments), no liquids, and not bulky (no full-size trees). Add `"season": <event id>` to the shortlist entry and say in the note when it must be ordered. Close to the last order date, prefer items the buyer can source fast. score.py adds a "season: … order by …" chip and a ×1.15 boost; items past the order date are scored down.

Never pick pets items (not a market in Iraq) or kids' toys/games unless the item is clearly trending (Ahmed's rule; ghost tests agree: toys pass 27% vs 31% average). Don't pick the same product again if it was already shown (`data/seen_titles.txt`) or is already in this batch; a new item of the same type that does something new is fine. Use Iraqi context: summer heat and dust, winter cold in December–February, power cuts, Ramadan and Eid timing, cars. Skip anything `data/taste.md` says gets skipped.

## 5. Price, score, prepare
```
node scrapers/aliexpress_search.js shortlist.json data/aliexpress.json
python3 score.py
python3 product_photo.py find      # cards whose photo is an ad video frame (AdSpyre, Facebook/Instagram ads): AliExpress candidates + sheets
# look at every data/judge/photo_fix/sheet_NN.jpg, write data/judge/photo_fix/answer.json, then:
python3 product_photo.py apply
python3 seed.py <batch-date> all
```
**Clear photos (Ahmed, 11 Dec).** Ad video frames (hands, a model, a closed box) are not product photos. `product_photo.py find` searches AliExpress for every ranked card whose photo is an ad frame and draws sheets: name | AD FRAME | #0 #1 #2. Open each sheet with the Read tool and compare: write `{"<id>": <0|1|2>}` for the candidate that shows the same product as the ad (same shape and function, not just the same category), or `null` if none does. A different product is worse than the ad frame. `apply` puts the picked listing photo on the card, keeps the frame in `ad_image_src`, and adds "Photo: ..." to the note. `seed.py` stops with an error while any ad-frame card is unanswered, so this step can't be skipped. Report `photos: {"replaced", "kept_ad_frame"}` in the run record.
The ranked order comes from `score.py`. `seed.py` writes `out/seed/manifest.json`, one item JSON per doc and photos, and appends the ASINs to `data/seen_asins.txt`.

## 6. Publish to the review page
- **Photos:** `Artifact` publish with `url` = the review page, `asset: true`, `file_paths` = the manifest photos (at most 25 per call; paths relative to `product-funnel/poc`). Save the returned `{photo path: asset id}` map as `out/seed/assets.json`, then run `python3 attach_images.py out/seed/assets.json`. It writes `image`/`image_id` into the item files and prints the batch writes; use absolute `file_path`s. For inbox items that already have an uploaded photo, reuse its id.
- **Instagram links:** `node scrapers/link_preview.js '[{"id","url"}]' data/inbox_previews.json` reads the public caption and image. Download the image with `curl -H "Referer: https://www.instagram.com/"`. Its server varies (`scontent-<region>.cdninstagram.com`; iad3, iad6, lga3 and ord5 hosts are allowed since 10 Dec). If `link_preview.js` finds no image, fetch the reel page with `curl -A "facebookexternalhit/1.1"` and use its `og:image`. If the host is still refused or the reel needs a login, use the uploaded screenshot, and name the refused host in `problems` ("ask Claude to allow <host>").
- **Network:** the Fedshi environment has open web access since 10 Dec (Ahmed's choice), so store, Instagram and Miswag image hosts all load. A host refusal now means the site itself blocked it, not the allowlist.
- **FreeSpyAds cards without a correct photo:** `photos` already tries the selling stores first (`image_from` says which store). If a card still has none, try `https://<store>/products.json` of the next stores on its FreeSpyAds page by hand; never use the FreeSpyAds `og/` image (it's a stats banner, not the product).
- **Items:** `ArtifactData batch` with at most 50 writes per call (send several calls when the batch is bigger), using the writes from `attach_images.py`. Never overwrite an existing doc: skip any `doc_id` already in `items`.
- Read back one page of `items` to confirm the batch is there.
- **Auto-requests (Ahmed, 10 Dec: "send all passes now"):** `python3 auto_filter.py request`. Requests that already existed and are still pending review get the card's current photo (funnel function `sourcing_request_photo`, Ahmed 11 Dec). It sends every published item with `auto_decision == "pass"` (floor passes and inbox items, not the shadow rejects) to the Commercial Platform as an International Request through the funnel function `sourcing_request`: same name, photo, duplicate key and fields as the page's Send button, landed range = Iraq price / 3 ±15%, medium quality, air. Items with no `http` photo can't be requested (the platform requires a photo); it lists them. So for every item, keep `image_src` = the photo's original web link (store, Amazon, AliExpress or Instagram `og:image`), including inbox items whose photo you uploaded: set it before the items batch. Then `ArtifactData batch` the decision writes in `out/seed/requests.json`, skipping any `doc_id` that already has a decision (never overwrite Ahmed's). The cards then show "Sent to Commercial Platform as REQ-…". **Clear photo or no request** (Ahmed, 12 Dec): a pass whose card still shows only an ad frame (no matching AliExpress listing, no store or TikTok Shop photo) is not sent; `request` lists it as "held on the review page" and Ahmed can send it with the Send button after fixing the photo. Put `requested: {"sent": n, "already": n, "no_photo": [names], "held_ad_frame": [names]}` in the run record. This is the only way a run may create `item_requests` rows; never insert into the table directly.

**Grow the shop watch list** (Ahmed wants Claude to keep finding stores like his examples). After the final ranking, rank the stores behind today's Facebook-ads products:
```
python3 -I scrapers/freespyads.py stores data/candidates.json data/judged.json <out_dir of the decisions list from step 1>
```
It scores each store by how many of its products passed the rules (+1), the judge (+2) and Ahmed's requests (+5, skips -1), writes `data/store_rank.json` and prints the best stores not yet watched whose FreeSpyAds page loads. Add the top 5 to `meta/shops`; a store behind two or more products Ahmed requested goes first, whatever its score (field `json`: append `{"domain", "why": "<score>, <n> products, e.g. ...", "added": <date>}` to `stores`; `update`, pinned to the version you read). Keep at most 60 stores (Ahmed, 9 Dec: grow the watch list; watched stores' new tests were requested 50% of the time, Amazon items about 21%): when full, drop the watched store with the lowest score in `data/store_rank.json` (or none of its new tests passed for a week). Also add Instagram shop accounts you come across to `instagram`. Say in the run record what you added and dropped (`shops_added`).

## 7. Finish the run record and report
`ArtifactData update` `runs/<batch-date>` (pinned):
```
{"status": "done" | "partial" | "failed",
 "finished_at": <now ISO>, "added": <all items published for this batch date>, "inbox_done": <n>,
 "coverage": {"crawled": n, "rules_rejected": n, "catalog_rejected": n, "judged": n, "passed": n, "not_judged": n},
 "agreement": {"agree": n, "total": n},
 "by_source": {"amazon_us_new_releases": n, "amazon_ae_bestsellers": n, ..., "fb_ads_us": n, "ig_shops": n, "inbox": n},
 "shops_added": ["domain or account: why"],
 "top": ["name 1", "name 2", "name 3", "name 4", "name 5"],
 "learned": "one or two sentences", "reasons_missing": <n>,
 "problems": ["what failed, in plain words"]}
```
- `partial` means a source failed. A small batch on a weak day is not a failure (Ahmed, 9 Dec: fewer but better); say in `problems` how many passed the floor.
- `failed` means nothing was published. Write `failed` with the problem as soon as the run can't continue, before giving up.

The review page shows this record as a status line at the top. Then end with a short summary for Ahmed:
  - how many items were added and where from;
  - the top 5;
  - what you learned from his decisions;
  - how many decisions still need a reason;
  - any source that failed.

If something blocks the run, still publish whatever is ready, and say what failed.

## 8. Send Ahmed the page and the report (every run, even a partial or failed one)
1. Write `out/report-<batch-date>.md`: title "Daily product picks <batch-date>", the status (done / partial / failed), how many items were added and from where, coverage (crawled, rejected by rules / catalog / judge, passed, not judged), agreement with Ahmed, the top 5 with one line each, what was learned, and the problems. Plain words, short; end with the page link https://claude.ai/artifact/X8GrUrWKedJv8iAp9e3jgT.
2. Send it with `SendUserFile` (`files: ["product-funnel/poc/out/report-<batch-date>.md"]`, `display: "render"`, `status: "proactive"`, caption "Today's picks are ready" or what went wrong).
3. Open the review page for him: `Artifact` with `action: "open"` and `url` = the review page.
4. Delete the funnel key copy: `rm -rf /root/.fedshi`.
5. End the session's final message with the same short summary and the page link.
If one of these tools isn't available, do the others and put the link in the final message.
