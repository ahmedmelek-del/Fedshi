# 1-week test (Part 1 proof of concept)

Builds a ranked list of item requests for Saturday's buyer batch.

```
bash crawl_all.sh                                                          # every source (see DAILY_RUN.md)
python3 prefilter.py data/amazon_new_releases.json data/candidates.json   # hard filters
# manual Fedshi-fit review → shortlist.json (wow, mass appeal, open in Iraq, video, dims)
node scrapers/aliexpress_search.js shortlist.json data/aliexpress.json    # China price/sold context
python3 score.py                                                           # → out/ranked.md, out/ranked.csv
```

The full daily procedure is DAILY_RUN.md. Amazon's new-release and best-seller lists were dropped on 16 Dec.
Blocked: Meta Ad Library (403 to automated browsers), TikTok Creative Center Top Products (needs login),
and Amazon Movers & Shakers (empty for headless browsers). Add those from manual exports.

## Phone review page

`review-page/index.html` is published at https://claude.ai/artifact/6HsPNRAAxKCWRH5XADyJxN. The items come from the artifact store (`items` collection, seeded from `out/ranked.csv`). Decisions are saved to `decisions/<item-id>` as {status, reasons, note, by, at}. Claude reads them back to tune the scoring.
