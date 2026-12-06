"""New products from the Instagram shops on the watch list, read straight from their Shopify stores.

Instagram itself blocks cloud browsers, and scheduled runs can't use the Apify connector, so the daily run reads
each watched shop's store (its host must be on the environment's network allowlist; Claude adds the host when it
adds a shop). Instagram accounts are found and checked in Claude's own sessions, with Apify.

Usage: python3 -I scrapers/ig_shops.py data/raw/ig_shops.json
Reads data/shops.json (the run's copy of meta/shops), else shops.json. A product is a candidate when it was
created in the last 30 days or it is the shop's main product (the one in the watch list).
"""
import datetime as dt
import html
import json
import re
import sys
import urllib.request

NEW_DAYS = 30


def get_json(url):
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (fedshi product research)'})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def main(out):
    shops = {}
    for path in ('data/shops.json', 'shops.json'):
        try:
            shops = json.load(open(path))
            break
        except (FileNotFoundError, ValueError):
            continue
    now = dt.datetime.now(dt.timezone.utc)
    rows, failed = [], []
    for s in shops.get('instagram', []):
        store = s.get('store')
        if not store:
            continue
        try:
            products = get_json(f'https://{store}/products.json?limit=30').get('products', [])
        except Exception as e:  # host not allowed yet, or the store is gone
            failed.append(f'{store}: {e}')
            continue
        for p in products:
            if re.search(r'shipping protection|insurance|mystery box|gift card|\btip\b|warranty', p['title'], re.I):
                continue
            created = dt.datetime.fromisoformat(p['created_at'])
            if (now - created).days > NEW_DAYS and p.get('handle') != s.get('product'):
                continue
            v = (p.get('variants') or [{}])[0]
            img = (p.get('images') or [{}])[0].get('src', '')
            body = re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', p.get('body_html') or ''))).strip()
            rows.append({
                'asin': f"IG-{re.sub(r'[^a-z0-9]+', '-', store.lower())}-{p['handle']}"[:110],
                'title': p['title'], 'url': f"https://{store}/products/{p['handle']}",
                'image_url': (img + ('&' if '?' in img else '?') + 'width=640') if img else '',
                'price': f"${float(v.get('price') or 0):.2f}", 'reviews': 0, 'rating': None,
                'signal': (f"Instagram shop @{s['account']} ({s.get('why', '')}): store price ${v.get('price')}"
                           f"{' (was $' + v['compare_at_price'] + ')' if v.get('compare_at_price') else ''}, "
                           f"product added {created.date()}"),
                'description': body[:300], 'category': 'Instagram shop', 'query': p['title'],
                'source': 'ig_shops', 'account': s['account'], 'store': store,
            })
    json.dump(rows, open(out, 'w'), ensure_ascii=False, indent=1)
    print(f'{len(rows)} products from {len(shops.get("instagram", []))} Instagram shops -> {out}'
          + (f'; failed: {"; ".join(failed)}' if failed else ''), file=sys.stderr)


if __name__ == '__main__':
    main(sys.argv[1])
