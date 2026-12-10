"""TikTok Shop products from EchoTik (claude.ai connector "EchoTik MCP"), turned into funnel rows.

The daily run calls the connector's call_api tool itself (see DAILY_RUN.md, "TikTok Shop (EchoTik)") and
saves each response (the JSON {path, method, status, data:{code, data:[...]}}) as a file in one folder.
This script reads those files and writes data/raw/tiktok.json, which crawl_all.sh merges like any source.

    python3 scrapers/echotik_source.py data/raw/echotik data/raw/tiktok.json

The plan of calls (CALLS below) is what the run should make: US top sellers rising this week and US/UK new
hits (first seen in the last 30 days), in the categories that fit Fedshi. Beauty, clothing, shoes, pets,
baby, food and jewelry are left out on purpose.
"""
import datetime as dt
import glob
import json
import os
import sys

CATS = {  # EchoTik level-1 category ids that suit Iraq COD gadgets
    '600001': 'Home Supplies', '600024': 'Kitchenware', '600942': 'Household Appliances',
    '601739': 'Phones & Electronics', '601755': 'Computers & Office', '603014': 'Sports & Outdoor',
    '604206': 'Toys & Hobbies', '604579': 'Tools & Hardware', '604968': 'Home Improvement',
    '605196': 'Automotive & Motorcycle',
}
SKIP_CATS = {'601450', '601152', '824328', '601352', '602118', '602284', '700437', '953224', '802184',
             '601303', '834312', '2344592', '856720', '801928', '700645'}


def calls(today=None):
    """The list of call_api queries for /api/v3/echotik/product/list (10 products each)."""
    today = today or dt.date.today()
    since = int((today - dt.timedelta(days=30)).strftime('%Y%m%d'))
    base = {'page_num': 1, 'page_size': 10, 'sort_type': 1, 'off_mark': 0, 'max_spu_avg_price': 60}
    out = []
    for cid in CATS:
        out.append({**base, 'region': 'US', 'category_id': cid, 'product_sort_field': 4, 'sales_trend_flag': 1})
        out.append({**base, 'region': 'US', 'category_id': cid, 'product_sort_field': 4, 'min_first_crawl_dt': since})
        out.append({**base, 'region': 'GB', 'category_id': cid, 'product_sort_field': 4, 'min_first_crawl_dt': since})
    return out


def first(v):
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except Exception:
            return v if v.startswith('http') else ''
    if isinstance(v, list) and v:
        x = v[0]
        return x.get('url', '') if isinstance(x, dict) else str(x)
    return ''


def to_row(p, today):
    region = (p.get('region') or 'US').upper()
    cc = 'gb' if region in ('GB', 'UK') else region.lower()
    fc = str(p.get('first_crawl_dt') or '')
    try:
        new = (today - dt.datetime.strptime(fc, '%Y%m%d').date()).days <= 30
    except ValueError:
        new = False
    price = p.get('spu_avg_price') or p.get('min_price')
    sym = '£' if cc == 'gb' else '$'
    usd = round(float(price) * (1.27 if cc == 'gb' else 1), 2) if price else None
    pid = str(p['product_id'])
    return {
        'asin': f'TT{pid}', 'title': (p.get('product_name') or '').strip(),
        'url': f'https://www.tiktok.com/view/product/{pid}',
        'image_url': first(p.get('original_cover_url')) or first(p.get('cover_url')),
        'price': f'${usd}' if usd else '', 'price_local': f'{sym}{price}' if price else '',
        'reviews': int(p.get('total_sale_cnt') or 0),  # units sold stands in for review count as demand proof
        'sold_period': int(p.get('total_sale_7d_cnt') or 0), 'sold_30d': int(p.get('total_sale_30d_cnt') or 0),
        'growth_pct': None, 'trend': {0: 'stable', 1: 'up', 2: 'down'}.get(p.get('sales_trend_flag')),
        'videos': int(p.get('total_video_cnt') or 0), 'creators': int(p.get('total_ifl_cnt') or 0),
        'rating': p.get('product_rating'), 'category': CATS.get(str(p.get('category_id')), str(p.get('category_id'))),
        'source': f"tiktok_{cc}_{'new' if new else 'top'}", 'region': region, 'launch_date': fc or None,
        'via': 'echotik',
    }


def main(folder, out):
    today = dt.date.today()
    rows, files, bad = {}, 0, []
    for f in sorted(glob.glob(os.path.join(folder, '*.json')) + glob.glob(os.path.join(folder, '*.txt'))):
        files += 1
        try:
            d = json.load(open(f))
            d = d.get('data', d)
            if d.get('code') not in (0, None):
                bad.append(f"{os.path.basename(f)}: {d.get('message')}")
                continue
            items = d.get('data') or []
        except Exception as e:
            bad.append(f'{os.path.basename(f)}: {e}')
            continue
        for p in items:
            if str(p.get('category_id')) in SKIP_CATS or not p.get('product_id'):
                continue
            r = to_row(p, today)
            rows.setdefault(r['asin'], r)
    json.dump(list(rows.values()), open(out, 'w'), indent=1, ensure_ascii=False)
    print(f'EchoTik: {len(rows)} products from {files} responses' + (f'; {len(bad)} failed: ' + ' | '.join(bad[:3]) if bad else ''),
          file=sys.stderr)


def api(folder):
    """Fetch the planned queries straight from EchoTik's API (open.echotik.live). The EchoTik username and password
    are a network secret on the Fedshi environment: the proxy adds them, so nothing here holds a key."""
    import time
    import urllib.parse
    import urllib.request
    os.makedirs(folder, exist_ok=True)
    fails = 0
    for i, q in enumerate(calls()):
        url = 'https://open.echotik.live/api/v3/echotik/product/list?' + urllib.parse.urlencode(q)
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'Accept': 'application/json'}), timeout=60) as r:
                d = json.load(r)
        except Exception as e:
            fails += 1
            print(f'EchoTik API call {i + 1}: {str(e)[:120]}', file=sys.stderr)
            if fails >= 3:
                print('EchoTik API: 3 failures, stopping (no key saved on the environment, or quota used up)', file=sys.stderr)
                return
            continue
        if d.get('code') not in (0, None):
            print(f"EchoTik API call {i + 1}: {d.get('message')}", file=sys.stderr)
            if any(w in str(d.get('message')).lower() for w in ('quota', 'credit', 'balance', 'limit')):
                return
            continue
        json.dump({'data': d}, open(os.path.join(folder, f'api_{i:02d}.json'), 'w'))
        time.sleep(0.5)


APIFY_ACTOR = 'lergassy~tiktok-shop-top-products-scraper'
APIFY_CATS = ['Home Supplies', 'Kitchenware', 'Household Appliances', 'Phones & Electronics', 'Tools & Hardware',
              'Automotive & Motorcycle', 'Sports & Outdoor', 'Home Improvement']


def apify(out):
    """TikTok Shop top products via the Apify actor (rising US sellers). The Apify token is a network secret for
    api.apify.com on the Fedshi environment; the proxy adds it. Free plan: about 20 rows from each of the first 2 inputs."""
    import urllib.request
    body = {'categories': APIFY_CATS, 'country': 'US', 'period': 'last7Day', 'sortBy': 'revenueGrowth',
            'maxResultsPerSource': 25, 'maxPrice': 60, 'productPageFields': True}
    url = f'https://api.apify.com/v2/acts/{APIFY_ACTOR}/run-sync-get-dataset-items?timeout=280'
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method='POST',
                                 headers={'Content-Type': 'application/json', 'Authorization': 'Bearer dummy'})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            items = json.load(r)
    except Exception as e:
        print(f'Apify TikTok: {str(e)[:160]}', file=sys.stderr)
        items = []
    rows = []
    for p in items:
        if p.get('type') != 'product' or not p.get('productId'):
            continue
        rows.append({
            'asin': f"TT{p['productId']}", 'title': p.get('title') or '', 'url': p.get('url') or '',
            'image_url': p.get('imageUrl') or ((p.get('imageUrls') or [''])[0]),
            'price': f"${p['avgSellingPrice']}" if p.get('avgSellingPrice') else '', 'price_local': '',
            'reviews': int(p.get('soldCount') or p.get('unitsSold') or 0), 'sold_period': int(p.get('unitsSold') or 0),
            'growth_pct': p.get('revenueGrowthPercent'), 'category': ' > '.join(p.get('categoryNames') or []),
            'source': 'tiktok_us_top', 'region': 'US', 'launch_date': p.get('launchDate'), 'via': 'apify',
        })
    json.dump(rows, open(out, 'w'), indent=1, ensure_ascii=False)
    print(f'Apify TikTok: {len(rows)} products', file=sys.stderr)


if __name__ == '__main__':
    if sys.argv[1:2] == ['plan']:
        print(json.dumps(calls(), indent=1))
    elif sys.argv[1:2] == ['api']:
        api(sys.argv[2])
    elif sys.argv[1:2] == ['apify']:
        apify(sys.argv[2])
    else:
        main(*sys.argv[1:3])
