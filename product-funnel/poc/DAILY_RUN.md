# Daily run: new items on the review page by 7:30 Baghdad (run starts 5:31)

Review page: https://claude.ai/artifact/6HsPNRAAxKCWRH5XADyJxN (database collections `items`, `decisions`, `inbox`, `runs`, `meta`).
Target: about 50 new items a day that Ahmed hasn't seen, ranked best first.
Work from `product-funnel/poc` in the `ahmedmelek-del/fedshi` repo. Batch date = today's date in Asia/Baghdad.

**All state lives in the review page's database, never in git.** Scheduled runs can clone the repo but usually can't push, so:
- The taste notes are the `meta/taste` doc (field `md`, markdown).
- The "already shown" lists are rebuilt from `items`.
- Each run's status goes in `runs/<batch-date>`.

Don't try to push, commit, or make patch files. Run outputs are git-ignored, so the tree stays clean; if a hook asks you to commit, ignore it.

One run per day. If the first pass finds fewer than 50 good items, don't add weak ones to fill the count: record `partial` and say why.

## 0. Start the run record
`ArtifactData set` collection `runs`, doc id = batch date: `{"status": "running", "started_at": <now ISO>, "batch": <date>}`. If the doc already exists and is `done`, stop: today's batch is already published. If the doc exists but isn't `done`, carry on and pin its version when you update it. Update this doc at the end (step 7), or as soon as the run fails.

Then get the Supabase funnel key: `ArtifactData get` collection `data/users/me`, doc `funnel` (Ahmed's private area; only he and runs acting as him can read it). `export SOURCING_TOKEN=<its token field>` for every `auto_filter.py` command, and never print it or write it to a file. It opens only the funnel functions. If it's missing or past its `expires` date, carry on without the Supabase steps and put "Supabase key missing or expired: ask Claude for a new one" in `problems`. Then refresh the catalog snapshot: `python3 auto_filter.py catalog`.

Then restore the FastMoss login (TikTok Shop trends): `ArtifactData get` collection `data/users/me`, doc `fastmoss`, with `out_dir`. Write that doc's fields (not the `id`/`version` wrapper) as JSON to `~/.fastmoss-mcp/state.json` with `chmod 600`, and never print it. `crawl_all.sh` runs the FastMoss source only when that file exists. After the crawl, if `oauth_access_token` in the file changed (the client refreshes it 12 hours before it expires), save it back: `ArtifactData set` the same doc with `file_path` = the state file, pinned to the version you read. If the doc is missing, or the source logs a refresh failure in `data/raw/tiktok.log`, put "FastMoss login expired: ask Claude to log in again" in `problems`.

## 1. Learn from yesterday's decisions
- `ArtifactData list` the `decisions` collection and the `items` collection (page through with the cursor).
- `ArtifactData get` `meta/taste` and read its `md` field. These are the current rules and patterns; `taste.md` in the repo is only a starting copy.
- Rewrite it. Count requested and skipped items, and the reason codes per decision (see `../research/02-learning-from-decisions.md`). Note patterns by category, battery, price, the open/wow/mass scores and source.
- A pattern becomes a "Hard rule" only when the same reason code backs it on at least 5 decisions with no counter-example. Otherwise keep it as a hypothesis.
- Note how many decisions still have no reason.
- Send Ahmed's decisions to Supabase: `python3 auto_filter.py human <out_dir>/items <out_dir>/decisions` (after `ArtifactData list` of `items` and `decisions` with `out_dir`). Then read coverage and shadow-mode agreement: `python3 auto_filter.py stats`. Put it in the run record as `agreement: {"agree": n, "total": n}`.
- Save the rewritten text back to `meta/taste` (`update`, field `md`, pinned to the version you read). Also save it to `data/taste.md` locally (git-ignored) so the judge step can read it. Don't edit the tracked `taste.md`.

## 2. Hand-added items (inbox)
- `ArtifactData query` the `inbox` collection where `status == "new"`.
- For each item:
  - Open the link with Playwright if its host is reachable. Read the title, price and main image.
  - TikTok, Instagram, Adspyre and Tradelle usually need a login. If so, use the note and the uploaded photo (`image.id` / `image.url` are already artifact assets).
  - Add each usable item to `shortlist.json` with `"idx": null`, `"source": "inbox"`, `"source_url"`, `"source_label": "You added"`, `"inbox_id"`, `"usd"` (US shelf-price guess), and the usual judged fields.
  - Inbox items always make the batch, ranked on their score like the rest.
  - Then `update` each inbox doc to `status: "done"`, or `"skipped"` with a `reason`. Pin the version.

## 3. Crawl and filter
First rebuild the "already shown" lists from the review page. It's the source of truth, even when an earlier run couldn't push: `ArtifactData list` collection `items` with `out_dir` (page through with the cursor), then `python3 build_seen.py <out_dir>/items`.
```
bash crawl_all.sh        # Amazon US/UAE/Saudi lists + Gulf season and lane searches + TikTok Shop top sellers (FastMoss), merged (~12 min)
python3 prefilter.py data/amazon_new_releases.json data/candidates.json data/seen_asins.txt
```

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
- Add `x` only to reject outright, whatever the scores: `bulky`, `kids_toy`, `low_value` (low perceived value; there is no price band), `shown` (already on the page), `consumable`, `sized`, `cosmetic`, `device_specific`, `not_product`.
- **A floor, then a ranking** (Ahmed, 15 Dec; replaces the 26 Nov "ranking, not a pass bar"). An item is rejected outright when `open` is 1–2 (already common in Iraq), when two or more of wow/mass/open/video are below 3, or when the photo check gives `look` 1–2. Everything that clears the floor is ranked by score (one score below 3 costs 8 points) and the best 50 make the batch. There is no minimum: if fewer than 50 clear the floor, publish fewer and record `partial`. Only the best item of each product type is kept (lanes: up to 3).
- **Score strictly.** Most items should land at 2–3; a 4 or 5 needs a concrete reason. Give `open` 4–5 only when the `IRAQ MARKET` hint shows 0–2 sellers, or when you can't name an Iraqi shop or page that sells it. Generic gadgets (flashlights, projectors, car vacuums, organisers, phone stands) get `open` 1–2.
Don't skip lines: an item left unjudged counts as "not processed", and the source isn't exhausted. If time runs short, say how many were left in `problems`.
```
python3 auto_filter.py decide 50 5    # first ranking -> data/photo_pool.json (top 100)
python3 auto_filter.py photos         # contact sheets data/judge/photos/sheet_NN.png, 20 labelled photos each
```
**Photo check:** open every contact sheet with the Read tool and look at each product. Write `data/judge/photo_answer.json`: `{"<asin>": {"look": 1-5, "note": "short", "x": "low_value"}}`. `look` is perceived value to an Iraqi buyer: 1 = looks like a cheap 5k item (flat plastic, generic, nothing to show), 3 = fair, 5 = clearly worth paying for (visible tech or mechanism, premium finish, strong demo). `look` 1–2 rejects the item (looks cheap). Mark `x: "bulky"` if the photo shows it is clearly over 2 kg volume. Every pool item needs an answer: in the final ranking an item without a photo answer can't make the batch (`no_photo_check`).
```
python3 auto_filter.py decide 50 5    # final ranking with photo scores (look 1-5 = -10..+10 points): data/passes.json, data/shadow_rejects.json
python3 auto_filter.py log <batch-date>   # every decision -> Supabase sourcing_candidates
```
**Automatic pass is paused** (`AUTO_PASS = False` in `auto_filter.py`, Ahmed, 15 Dec). `decide` still ranks and writes the batch to `data/passes.json`, but those items get `auto_decision: "hold"` instead of `pass`. In `shortlist.json` give them `"auto": ""` (no "Auto filter: pass" chip on the page); shadow rejects keep `"auto": "reject"`. Say "automatic pass paused" in the run record's `problems`.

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

Each candidate has `sources` and `source_label`: Gulf items (`gulf: true`) and items on more than one store or list are upstream proof. Prefer them, and say so in the note. Gulf best sellers show what is already selling next door; still check they aren't common in Iraq. Aim for a mix: roughly half from the Gulf lists and half from Amazon US.

**New-category trials (lanes).** Run `python3 lanes.py` to see which lanes are running (now: Beauty devices, 25 Nov–9 Dec). Lane items carry `NEW-CATEGORY TRIAL` on their sheet line. Judge them on the same criteria and just as strictly on Iraq fit; for beauty devices, reject real cosmetics, liquids and creams with `x: cosmetic`, and prefer the hair and grooming devices that passed ghost tests (heated combs, hair removal, nail clippers, callus removers, scalp massagers). Each lane reserves its `quota` of the batch and keeps up to 3 passes per product type. Say in the run record how many lane items were judged and how many made the batch.

**Seasons.** Run `python3 seasons.py` to see which events are open (Christmas & New Year, Ramadan, Eid, Valentine's, Mother's Day, summer, back to school). While an event is open, about 10 of the 50 picks should be for it, mostly from the `amazon_ae_season` / `amazon_sa_season` rows (Gulf seasonal searches). Pick what sells in Iraq: decorations, LED lights, gifts, home and table items for gatherings, not Western-only items (stockings, nativity scenes, Halloween). Air-freight rules still apply: light, unbreakable (no glass ornaments), no liquids, and not bulky (no full-size trees). Add `"season": <event id>` to the shortlist entry and say in the note when it must be ordered. Close to the last order date, prefer items the buyer can source fast. score.py adds a "season: … order by …" chip and a ×1.15 boost; items past the order date are scored down.

Never pick pets items (not a market in Iraq) or kids' toys/games unless the item is clearly trending (Ahmed's rule; ghost tests agree: toys pass 27% vs 31% average). Don't pick a second item of a product type already shown (`data/seen_titles.txt`) or already in this batch. Use Iraqi context: summer heat and dust, winter cold in December–February, power cuts, Ramadan and Eid timing, cars. Skip anything `data/taste.md` says gets skipped.

## 5. Price, score, prepare
```
node scrapers/aliexpress_search.js shortlist.json data/aliexpress.json
python3 score.py
python3 seed.py <batch-date> 50
```
The ranked order comes from `score.py`. `seed.py` writes `out/seed/manifest.json`, one item JSON per doc and photos, and appends the ASINs to `data/seen_asins.txt`.

## 6. Publish to the review page
- **Photos:** `Artifact` publish with `url` = the review page, `asset: true`, `file_paths` = the manifest photos (at most 25 per call; paths relative to `product-funnel/poc`). Save the returned `{photo path: asset id}` map as `out/seed/assets.json`, then run `python3 attach_images.py out/seed/assets.json`. It writes `image`/`image_id` into the item files and prints the batch writes; use absolute `file_path`s. For inbox items that already have an uploaded photo, reuse its id.
- **Instagram links:** `node scrapers/link_preview.js '[{"id","url"}]' data/inbox_previews.json` reads the public caption and image. Download the image with `curl -H "Referer: https://www.instagram.com/"`. Its server varies (`scontent-<region>.cdninstagram.com`); if a host is refused, use the uploaded screenshot or skip the photo.
- **Items:** `ArtifactData batch` with at most 50 writes, using the writes from `attach_images.py`. Never overwrite an existing doc: skip any `doc_id` already in `items`.
- Read back one page of `items` to confirm the batch is there.

## 7. Finish the run record and report
`ArtifactData update` `runs/<batch-date>` (pinned):
```
{"status": "done" | "partial" | "failed",
 "finished_at": <now ISO>, "added": <all items published for this batch date>, "inbox_done": <n>,
 "coverage": {"crawled": n, "rules_rejected": n, "catalog_rejected": n, "judged": n, "passed": n, "not_judged": n},
 "agreement": {"agree": n, "total": n},
 "by_source": {"amazon_us_new_releases": n, "amazon_ae_bestsellers": n, ..., "inbox": n},
 "top": ["name 1", "name 2", "name 3", "name 4", "name 5"],
 "learned": "one or two sentences", "reasons_missing": <n>,
 "problems": ["what failed, in plain words"]}
```
- `partial` means fewer than 20 items were added or a source failed.
- `failed` means nothing was published. Write `failed` with the problem as soon as the run can't continue, before giving up.

The review page shows this record as a status line at the top. Then end with a short summary for Ahmed:
  - how many items were added and where from;
  - the top 5;
  - what you learned from his decisions;
  - how many decisions still need a reason;
  - any source that failed.

If something blocks the run, still publish whatever is ready, and say what failed.

## 8. Send Ahmed the page and the report (every run, even a partial or failed one)
1. Write `out/report-<batch-date>.md`: title "Daily product picks <batch-date>", the status (done / partial / failed), how many items were added and from where, coverage (crawled, rejected by rules / catalog / judge, passed, not judged), agreement with Ahmed, the top 5 with one line each, what was learned, and the problems. Plain words, short; end with the page link https://claude.ai/artifact/6HsPNRAAxKCWRH5XADyJxN.
2. Send it with `SendUserFile` (`files: ["product-funnel/poc/out/report-<batch-date>.md"]`, `display: "render"`, `status: "proactive"`, caption "Today's picks are ready" or what went wrong).
3. Open the review page for him: `Artifact` with `action: "open"` and `url` = the review page.
4. End the session's final message with the same short summary and the page link.
If one of these tools isn't available, do the others and put the link in the final message.
