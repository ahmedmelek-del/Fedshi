#!/usr/bin/env bash
# Crawl every Amazon source in parallel, then merge into data/amazon_new_releases.json.
#   US new releases                  (what's new and selling in the US)
#   UAE + Saudi new releases         (new in the Gulf, one step before Iraq)
#   UAE + Saudi + US best sellers    (already proven; US best sellers widen the pool)
#   UAE + Saudi seasonal searches    (only for events open now, see seasons.py)
#   UAE + Saudi lane searches        (new categories on trial, see lanes.py)
#   US Facebook-ads winners + new stores (FreeSpyAds: free, daily; products many stores pay to advertise)
#   Instagram shops on the watch list (their Shopify stores; new products)
#   More like this                   (look-alikes of Ahmed's recent requests: Facebook ads + Amazon UAE/Saudi)
#   TikTok Shop top sellers          (FastMoss: US, UK, Malaysia, Thailand; 10 categories)
# Run from product-funnel/poc. Takes about 10 minutes.
set -u
mkdir -p data/raw
S=scrapers/amazon_new_releases.js
node $S data/raw/us_nr.json 2>data/raw/us_nr.log &
HOST=www.amazon.ae node $S data/raw/ae_nr.json 2>data/raw/ae_nr.log &
HOST=www.amazon.sa node $S data/raw/sa_nr.json 2>data/raw/sa_nr.log &
wait
HOST=www.amazon.ae LIST=bestsellers node $S data/raw/ae_bs.json 2>data/raw/ae_bs.log &
HOST=www.amazon.sa LIST=bestsellers node $S data/raw/sa_bs.json 2>data/raw/sa_bs.log &
LIST=bestsellers node $S data/raw/us_bs.json 2>data/raw/us_bs.log &
python3 seasons.py crawl &
python3 lanes.py crawl &
python3 -I scrapers/freespyads.py crawl data/raw/fb_ads.json 2>data/raw/fb_ads.log &
python3 -I scrapers/ig_shops.py data/raw/ig_shops.json 2>data/raw/ig_shops.log &
# More like this: look-alikes of items Ahmed requested in the last 3 weeks (needs the step-1 dump in DUMP).
[ -n "${DUMP:-}" ] && python3 -I scrapers/similar.py "$DUMP" data/raw/similar.json 2>data/raw/similar.log &
# TikTok Shop trends (FastMoss): paused since 2 Dec (credits used up). Runs only with FASTMOSS=on and the login restored.
# TikTok Shop (EchoTik connector): the run saves its call_api responses in data/raw/echotik/ before this script (DAILY_RUN.md).
# Without saved answers, it calls EchoTik's API and Apify directly (keys are network secrets on the environment).
(ls data/raw/echotik/* >/dev/null 2>&1 || python3 -I scrapers/echotik_source.py api data/raw/echotik 2>data/raw/echotik_api.log
 python3 -I scrapers/echotik_source.py data/raw/echotik data/raw/tiktok.json 2>data/raw/tiktok.log) &
python3 -I scrapers/echotik_source.py apify data/raw/tiktok_apify.json 2>data/raw/tiktok_apify.log &
[ "${FASTMOSS:-off}" = on ] && [ -f ~/.fastmoss-mcp/state.json ] && (cd scrapers && python3 fastmoss_source.py ../data/raw/tiktok.json 2>../data/raw/tiktok.log) &
wait
tail -n1 data/raw/*.log
python3 merge_sources.py data/raw/us_nr.json data/raw/ae_nr.json data/raw/sa_nr.json data/raw/ae_bs.json data/raw/sa_bs.json data/raw/us_bs.json data/raw/season_*.json data/raw/lane_*.json data/raw/fb_ads.json data/raw/ig_shops.json data/raw/similar.json data/raw/tiktok.json data/raw/tiktok_apify.json \
  > data/amazon_new_releases.json
