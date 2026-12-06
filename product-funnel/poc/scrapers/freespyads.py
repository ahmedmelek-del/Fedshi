"""Facebook-ads winning products and new one-product stores, from FreeSpyAds (free, no login, updated daily).

FreeSpyAds scans the US Facebook Ad Library, follows each ad to its store and groups the same item across stores.
A product many separate stores keep paying to advertise is usually selling. Two kinds of rows come out:
  fb_ads_us        products on the winning, new-product and niche lists (stores, active ads, new ads in 7 days)
  fb_ads_newstore  the main product of stores that started advertising in the last week ("more stores like these")
  fb_ads_watch     new tests (ads running 14 days or less) by the stores on our watch list, shops.json

Usage:
  python3 -I scrapers/freespyads.py crawl data/raw/fb_ads.json      # lists + product pages, about 4 minutes
  python3 -I scrapers/freespyads.py photos data/photo_pool.json     # AliExpress photo for pool rows without one
Rows have the Amazon-scraper shape: asin "FS-<slug>", title, url (a store's product page), image_url (empty:
FreeSpyAds shows no product photos; the photos step fills it), price "$<median>", reviews = active ads,
signal (one line for the judge sheet), category, source.
"""
import html
import json
import re
import subprocess
import sys
import time
import urllib.request

BASE = 'https://freespyads.io'
# Niches that can fit Fedshi. Left out on purpose: fashion, beauty, hair care, pet, supplements, jewelry,
# oral care and personalized gifts (Ahmed's rules: no clothing, cosmetics, liquids or pets).
NICHES = ['car-accessories', 'tools', 'home', 'kitchen', 'gadgets', 'health', 'tech-and-phone',
          'outdoor-and-garden', 'home-decor', 'seasonal', 'fitness', 'sleep', 'baby-and-toys', 'crafts-and-diy']
SKIP_NICHE = re.compile(r'fashion|beauty|hair|pet|supplement|jewel|oral|personali', re.I)
MIN_STORES = 5      # one store can be lucky; several stores paying for ads is a market signal
MIN_NEW_7D = 30     # fresh ads this week: still scaling, not old ads left running
MAX_PRODUCT_PAGES = 260


def get(path, tries=4):
    url = path if path.startswith('http') else BASE + path
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (fedshi product research)'})
            with urllib.request.urlopen(req, timeout=40) as r:
                return r.read().decode('utf-8', 'replace')
        except Exception as e:  # 503 under load: back off and retry
            if k == tries - 1:
                print(f'failed {url}: {e}', file=sys.stderr)
                return ''
            time.sleep(4 * (k + 1))
    return ''


def cells(row):
    return [html.unescape(re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', c))).strip()
            for c in re.findall(r'<td[^>]*>(.*?)</td>', row, re.S)]


def num(s):
    s = (s or '').replace(',', '').replace('+', '').strip()
    return int(s) if s.isdigit() else 0


def product_lists():
    """Product rows from the winning list, the new-products list and the niche lists."""
    found = {}
    pages = ['/winning-products', '/new-products'] + [f'/winning-products/{n}' for n in NICHES]
    for page in pages:
        t = get(page)
        for row in re.findall(r'<tr>.*?</tr>', t, re.S):
            m = re.search(r'href="/products/([^"]+)"', row)
            if not m:
                continue
            c = [x for x in cells(row) if x]
            if c and c[0].isdigit():  # niche lists start with a rank column
                c = c[1:]
            niche = re.search(r'href="/winning-products/([^"]+)"', row)
            # [name, (niche), stores, active ads, new 7d, first ad]
            name, rest = c[0], c[1:]
            if niche and rest and not rest[0][:1].isdigit():
                rest = rest[1:]
            slug = m.group(1)
            row_d = found.setdefault(slug, {'slug': slug, 'name': name, 'lists': [],
                                            'niche': niche.group(1) if niche else page.rsplit('/', 1)[-1]})
            if len(rest) >= 4:
                row_d.update(stores=num(rest[0]), ads=num(rest[1]), new7d=num(rest[2]), first_ad=rest[3])
            row_d['lists'].append(page.rsplit('/', 1)[-1])
        time.sleep(0.5)
    return found


def product_page(slug):
    """Median price, longest-running ad, top stores and one store product link."""
    t = get(f'/products/{slug}')
    out = {}
    m = re.search(r'between \$([\d.,]+) and \$([\d.,]+) \(median \$([\d.,]+)\)', t)
    if m:
        out['price_lo'], out['price_hi'], out['median'] = (float(x.replace(',', '')) for x in m.groups())
    m = re.search(r'longest-running one has been live for (\d+) days', t)
    out['longest_days'] = int(m.group(1)) if m else 0
    out['stores_top'] = re.findall(r'href="/stores/([^"]+)"', t)[:10]
    m = re.search(r'product-ads\?key=([^"&]+)', t)
    out['store_url'] = 'https://' + html.unescape(m.group(1)) if m else ''
    return out


def new_stores():
    """Stores that started advertising in the last week, with their main product."""
    rows = []
    t = get('/new-stores')
    for row in re.findall(r'<tr>.*?</tr>', t, re.S):
        m = re.search(r'href="/stores/([^"]+)"', row)
        c = cells(row)
        if not m or len(c) < 5:
            continue
        domain, niche, product, ads, first = m.group(1), c[1], c[2], num(c[3]), c[4]
        if not product or 'Landing page' in product or SKIP_NICHE.search(niche):
            continue
        rows.append({'domain': domain, 'niche': niche, 'name': product, 'ads': ads, 'first_ad': first})
    return rows


def store_product(domain, name):
    """The store's product link and price for its main product (from the FreeSpyAds store page)."""
    t = get(f'/stores/{domain}')
    for row in re.findall(r'<tr>.*?</tr>', t, re.S):
        if name.lower()[:25] in html.unescape(re.sub(r'<[^>]+>', ' ', row)).lower():
            link = re.search(r'class="sp-open" href="([^"]+)"', row)
            price = re.search(r'\$([\d.]+)', re.sub(r'<[^>]+>', ' ', row))
            return (html.unescape(link.group(1)) if link else ''), (float(price.group(1)) if price else 0)
    return '', 0


def tracked_stores():
    """New products (ads running 14 days or less) from the stores on our watch list: data/shops.json (the run's copy
    of the review page's meta/shops doc, which grows every day), else the starting list shops.json."""
    shops = {}
    for path in ('data/shops.json', 'shops.json'):
        try:
            shops = json.load(open(path))
            break
        except (FileNotFoundError, ValueError):
            continue
    rows = []
    for st in shops.get('stores', []):
        domain = st['domain']
        t = get(f'/stores/{domain}', tries=2)
        for row in re.findall(r'<tr>.*?</tr>', t, re.S):
            c = cells(row)
            link = re.search(r'class="sp-open" href="([^"]+)"', row)
            if len(c) < 6 or not link:
                continue
            name = re.sub(r'\s*↗$', '', c[0]).strip()
            longest = num(re.sub(r'\D', '', c[4]))
            if not name or longest > 14:  # only the store's new tests
                continue
            price = re.search(r'([\d.]+)', c[5])
            slug = re.sub(r'[^a-z0-9]+', '-', (domain + '-' + name).lower()).strip('-')
            rows.append({
                'asin': 'FS-watch-' + slug[:70], 'title': name[:1].upper() + name[1:],
                'url': html.unescape(link.group(1)), 'image_url': '',
                'price': f'${float(price.group(1)):.2f}' if price else '', 'reviews': num(c[2]), 'rating': None,
                'stores': num(c[1]) + 1, 'store': domain,
                'signal': (f"New test by watched store {domain} ({st.get('why', '')}): {num(c[2])} active ads, "
                           f"running {longest} days, {num(c[1])} other stores"),
                'category': 'FB ads: watched store', 'query': name, 'source': 'fb_ads_watch',
                'source_page': f'{BASE}/stores/{domain}',
            })
        time.sleep(0.5)
    print(f"{len(rows)} new tests from {len(shops.get('stores', []))} watched stores", file=sys.stderr)
    return rows


WATCH_PER_STORE = 12


def crawl(out):
    rows = []
    found = product_lists()
    keep = [p for p in found.values()
            if p.get('stores', 0) >= MIN_STORES and p.get('new7d', 0) >= MIN_NEW_7D and not SKIP_NICHE.search(p['niche'])]
    keep.sort(key=lambda p: -p['new7d'])
    for i, p in enumerate(keep):
        d = {}
        if i < MAX_PRODUCT_PAGES:  # the fastest-scaling ones get their product page (price, store link)
            d = product_page(p['slug'])
            time.sleep(0.3)
        med = d.get('median', 0)
        signal = (f"US Facebook ads: {p['stores']} stores, {p['ads']:,} active ads, +{p['new7d']:,} new in 7 days, "
                  f"first ad {p['first_ad']}, longest ad {d.get('longest_days', 0)} days")
        rows.append({
            'asin': 'FS-' + p['slug'][:80], 'title': p['name'][:1].upper() + p['name'][1:],
            'url': d.get('store_url') or f"{BASE}/products/{p['slug']}", 'image_url': '',
            'price': f'${med:.2f}' if med else '', 'reviews': p['ads'], 'rating': None,
            'stores': p['stores'], 'new7d': p['new7d'], 'first_ad': p['first_ad'],
            'longest_ad_days': d.get('longest_days', 0), 'stores_top': d.get('stores_top', []),
            'signal': signal, 'category': f"FB ads: {p['niche']}", 'query': p['name'],
            'source': 'fb_ads_us', 'source_page': f"{BASE}/products/{p['slug']}",
        })
    seen_names = {r['title'].lower() for r in rows}
    # Stores that advertise many of today's winners test products for a living: report them so the watch list grows.
    from collections import Counter
    serial = Counter(d for r in rows for d in r.get('stores_top', []))
    json.dump(serial.most_common(40), open(out.replace('.json', '_serial_stores.json'), 'w'))
    ns = new_stores()
    for s in ns:
        if s['name'].lower() in seen_names:
            continue
        link, price = store_product(s['domain'], s['name'])
        time.sleep(0.3)
        slug = re.sub(r'[^a-z0-9]+', '-', s['domain'].lower()).strip('-')
        rows.append({
            'asin': 'FS-store-' + slug[:70], 'title': s['name'][:1].upper() + s['name'][1:],
            'url': link or f"https://{s['domain']}", 'image_url': '', 'price': f'${price:.2f}' if price else '',
            'reviews': s['ads'], 'rating': None, 'stores': 1, 'first_ad': s['first_ad'], 'store': s['domain'],
            'signal': f"New store {s['domain']} started US Facebook ads on {s['first_ad']}: {s['ads']} active ads",
            'category': f"FB ads new store: {s['niche']}", 'query': s['name'],
            'source': 'fb_ads_newstore', 'source_page': f"{BASE}/stores/{s['domain']}",
        })
        seen_names.add(s['name'].lower())
    # Watched stores' new tests that aren't already on the lists above (fewest other stores first = earliest).
    per_store, watch = {}, []
    for w in sorted(tracked_stores(), key=lambda w: w['stores']):
        if w['title'].lower() in seen_names or per_store.get(w['store'], 0) >= WATCH_PER_STORE:
            continue
        seen_names.add(w['title'].lower())
        per_store[w['store']] = per_store.get(w['store'], 0) + 1
        watch.append(w)
    rows += watch
    json.dump(rows, open(out, 'w'), ensure_ascii=False, indent=1)
    print(f'{len(watch)} new tests from watched stores; {len(found)} products listed, {len(keep)} with {MIN_STORES}+ stores and {MIN_NEW_7D}+ new ads; '
          f'{len(ns)} new stores -> {len(rows)} rows in {out}', file=sys.stderr)


def photos(pool_path, cand_path='data/candidates.json'):
    """FreeSpyAds has no product photos: take the top AliExpress result's photo for pool rows without one,
    and write it into the photo pool and the candidates file."""
    pool = json.load(open(pool_path))
    need = [r for r in pool if not r.get('image_url') and str(r.get('asin', '')).startswith('FS-')]
    if not need:
        print('no FreeSpyAds rows without a photo', file=sys.stderr)
        return
    tmp = 'data/fs_photo_queries.json'
    json.dump([{'id': r['asin'], 'query': r.get('query') or r['title']} for r in need], open(tmp, 'w'))
    subprocess.run(['node', 'scrapers/aliexpress_search.js', tmp, 'data/fs_photo_ali.json'], check=False)
    try:
        ali = json.load(open('data/fs_photo_ali.json'))
    except (FileNotFoundError, ValueError):
        ali = {}
    img = {}
    for k, v in ali.items():
        res = [x for x in v.get('results', []) if x.get('image')]
        if res:
            img[k] = re.sub(r'_\.avif$', '', res[0]['image'])
    for path, rows in ((pool_path, pool), (cand_path, None)):
        rows = rows if rows is not None else json.load(open(path))
        for r in rows:
            if r.get('asin') in img and not r.get('image_url'):
                r['image_url'] = img[r['asin']]
                r['image_from'] = 'AliExpress search (similar product)'
        json.dump(rows, open(path, 'w'), ensure_ascii=False)
    print(f'photos for {len(img)} of {len(need)} FreeSpyAds rows', file=sys.stderr)


if __name__ == '__main__':
    {'crawl': crawl, 'photos': photos}[sys.argv[1]](*sys.argv[2:])
