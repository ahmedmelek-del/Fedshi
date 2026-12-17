#!/usr/bin/env bash
# Crawl every source in parallel, then merge into data/amazon_new_releases.json (the name is historical).
# Amazon new-release and best-seller lists were cut on 16 Dec (Ahmed: 0-8% requested; generic shop items, not
# dropshipping winners). Amazon is still searched for Gulf seasonal items and look-alikes of requested items.
#   UAE + Saudi seasonal searches    (only for events open now, see seasons.py)
#   US Facebook-ads winners + new stores (FreeSpyAds: free, daily; products many stores pay to advertise)
#   Instagram shops on the watch list (their Shopify stores; new products)
#   More like this                   (look-alikes of Ahmed's recent requests: Facebook ads + Amazon UAE/Saudi)
#   TikTok Shop top sellers          (EchoTik API + Apify actor; keys are network secrets on the environment)
#   Instagram + TikTok hashtags      (Arabic "useful products" / COD posts and videos; Apify)
#   Meta Ad Library Gulf + Iraq      (Gulf ads running 14+ days = candidates; Iraq ads = saturation list; Apify)
#   AliExpress hot products          (ship to Iraq, 300+ orders in 30 days; AliExpress Affiliate API)
# Run from product-funnel/poc. Takes about 5 minutes.
set -u
mkdir -p data/raw
python3 seasons.py crawl &
# Lanes (lanes.py) ended 9 Dec; add `python3 lanes.py crawl &` back here only when Ahmed starts a new one.
python3 -I scrapers/freespyads.py crawl data/raw/fb_ads.json 2>data/raw/fb_ads.log &
python3 -I scrapers/ig_shops.py data/raw/ig_shops.json 2>data/raw/ig_shops.log &
# More like this: look-alikes of items Ahmed requested in the last 3 weeks (needs the step-1 dump in DUMP).
[ -n "${DUMP:-}" ] && python3 -I scrapers/similar.py "$DUMP" data/raw/similar.json 2>data/raw/similar.log &
# TikTok Shop (EchoTik connector): the run saves its call_api responses in data/raw/echotik/ before this script (DAILY_RUN.md).
# Without saved answers, it calls EchoTik's API and Apify directly (keys are network secrets on the environment).
(ls data/raw/echotik/* >/dev/null 2>&1 || python3 -I scrapers/echotik_source.py api data/raw/echotik 2>data/raw/echotik_api.log
 python3 -I scrapers/echotik_source.py data/raw/echotik data/raw/tiktok.json 2>data/raw/tiktok.log) &
python3 -I scrapers/echotik_source.py apify data/raw/tiktok_apify.json 2>data/raw/tiktok_apify.log &
# Added 17 Dec (Ahmed: more reliable sources). Apify needs the key on the environment; AliExpress needs its key
# copied from the review page to /root/.fedshi/aliexpress.txt (DAILY_RUN.md step 0). Without keys they output nothing.
python3 -I scrapers/apify_sources.py ig data/raw/ig_hashtag.json 2>data/raw/ig_hashtag.log &
python3 -I scrapers/apify_sources.py tiktok data/raw/tiktok_video.json 2>data/raw/tiktok_video.log &
python3 -I scrapers/apify_sources.py meta data/raw/meta_ads.json 2>data/raw/meta_ads.log &
python3 -I scrapers/aliexpress_hot.py data/raw/ali_hot.json 2>data/raw/ali_hot.log &
wait
tail -n1 data/raw/*.log
python3 merge_sources.py data/raw/season_*.json data/raw/lane_*.json data/raw/fb_ads.json data/raw/ig_shops.json data/raw/similar.json data/raw/tiktok.json data/raw/tiktok_apify.json \
  data/raw/ig_hashtag.json data/raw/tiktok_video.json data/raw/meta_ads.json data/raw/ali_hot.json \
  > data/amazon_new_releases.json
