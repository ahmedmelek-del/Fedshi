# Moving the product funnel to the new Claude account (16 Dec 2026)

The review page, its database, the 5:31 daily task and the other artifacts belong to the **old** account's organization.
The new account can't open them. The code is already in this repo. This file lists what to do on each side.

## A. In the old account (Ahmed)

1. Open a Claude Code session in the old account on the `ahmedmelek-del/Fedshi` repo.
2. Paste the prompt below as the first message. It exports the data into the repo on a new branch, `migration-2026-12-16`.
3. When it says it has pushed, tell the new account's session "export is pushed".
4. **Don't turn off the old daily task yet.** Turn it off on switch day, once the new page and task work. The new session will tell you when. Until then the old page keeps getting items, and a second small export closes the gap.

### Prompt to paste in the old account

```
Export the product funnel's review page data so it can move to my new Claude account. Read only; change nothing on the page.

Review page: https://claude.ai/artifact/6HsPNRAAxKCWRH5XADyJxN

1. Branch: git checkout -b migration-2026-12-16 (from origin/main or claude/youthful-archimedes-eiblt7, whichever is newer).
2. With the artifact database tools, list every doc (page through with the cursor) of these collections and save each one as JSON under migration/review-page/<collection>/<doc id>.json:
   items, decisions, runs, inbox, meta (all docs: taste, shops, iraq_ads, adspyre_last and any others).
   Do NOT export anything under data/users (it holds the Supabase funnel key and logins). Never print or commit a key.
3. Photos: for every items doc and inbox doc whose photo is an uploaded artifact asset (image / image_id, especially inbox items
   with no web link in image_src), download the asset into migration/review-page/assets/<asset id>.<ext>. Skip photos that
   already have an http image_src. If downloading assets isn't possible, list the ids in migration/review-page/assets/MISSING.md.
4. Other artifacts: save the HTML of https://claude.ai/artifact/PomtUTAbQA9sSYJyjUnJBo (interactive plan) and
   https://claude.ai/artifact/FwayBPLMHthxvAyTnSdKS5 (ghost test calculator) to migration/artifacts/<name>.html, and export
   the Claude Docs plan https://claude.ai/artifact/K761gprVPDW2ZTH75zZvKS as markdown to migration/artifacts/plan.md.
5. Scheduled tasks: list mine and save each one's name, schedule and full prompt to migration/scheduled-tasks.md. Don't change them.
6. Source report: from items + decisions, write migration/source-report.md. Use only my own decisions (ignore by: "auto").
   For each source (the item's source / source_label), give per week since 1 Dec: items shown, requested, skipped, later,
   request rate, top 3 skip reasons with counts, and 3 example skipped names. Then the same for the last 7 days only.
   Add a short list of the 15 most recent skips with the reason and source. Plain tables, no opinions.
7. Commit (message "Export review page data for the account move") and push the branch. Tell me the file counts.
```

## B. In the new account (Ahmed)

1. **Apify and EchoTik keys:** Settings → cloud environment **Fedshi** → network secrets. Add the Apify token for `api.apify.com` (Authorization: Bearer) and the EchoTik key for `open.echotik.live` (Basic: key as username, secret as password). Without them there is no TikTok Shop source.
2. **Supabase:** connect the Supabase connector in this account, so Claude can issue a new funnel key (`public.sourcing_issue_token()`) and save it in the new page's private area. The old key stays in the old page.
3. **AdSpyre pull on your PC:** once the new page exists, tell the PC session the new link. Also copy `adspyre/tools/adspyre_reader.js` and `adspyre/tools/adspyre_build.py` into this repo (`product-funnel/adspyre/tools/`), so the scripts aren't only on one PC.

## C. Claude does in the new account (after A is pushed)

1. Publish the review page from `product-funnel/poc/review-page/index.html` and load `migration/review-page/` into its database (items, decisions, runs, inbox, meta). Re-upload asset photos.
2. Save the new funnel key in the page's private area (`data/users/me`, doc `funnel`).
3. Change the page link in CLAUDE.md, DAILY_RUN.md, ADSPYRE.md and the poc README.
4. Do a full test run without publishing, then recreate the daily task at 5:31 Baghdad.
5. Switch day: Ahmed turns off the old daily task, the remaining items are exported once more, and the new task takes over.
