"""Facebook-ads winning products and new one-product stores, from FreeSpyAds (free, no login, updated daily).

FreeSpyAds scans the US Facebook Ad Library, follows each ad to its store and groups the same item across stores.
A product many separate stores keep paying to advertise is usually selling. Two kinds of rows come out:
  fb_ads_us        products on the winning, new-product and niche lists (stores, active ads, new ads in 7 days)
  fb_ads_newstore  the main product of stores that started advertising in the last week ("more stores like these")
  fb_ads_watch     new tests (ads running 14 days or less) by the stores on our watch list, shops.json

Usage:
  python3 -I scrapers/freespyads.py crawl data/raw/fb_ads.json      # open dataset + product pages, about 6 minutes
  python3 -I scrapers/freespyads.py photos data/photo_pool.json     # AliExpress photo for pool rows without one
  python3 -I scrapers/freespyads.py stores data/candidates.json data/judged.json <decisions out_dir>
                                                                    # rank stores for the watch list
Rows have the Amazon-scraper shape: asin "FS-<slug>", title, url (a store's product page), image_url (empty:
FreeSpyAds shows no product photos; the photos step fills it), price "$<median>", reviews = active ads,
signal (one line for the judge sheet), category, source.
"""
import datetime as dt
import html
import json
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request

BASE = 'https://freespyads.io'
# Niches that can fit Fedshi. Left out on purpose: fashion, beauty, hair care, pet, supplements, jewelry,
# oral care and personalized gifts (Ahmed's rules: no clothing, cosmetics, liquids or pets).
NICHES = ['car-accessories', 'tools', 'home', 'kitchen', 'gadgets', 'health', 'tech-and-phone',
          'outdoor-and-garden', 'home-decor', 'seasonal', 'fitness', 'sleep', 'baby-and-toys', 'crafts-and-diy']
SKIP_NICHE = re.compile(r'fashion|beauty|hair|pet|supplement|jewel|oral|personali', re.I)
MIN_STORES = 5      # one store can be lucky; several stores paying for ads is a market signal
MIN_NEW_7D = 30     # fresh ads this week: still scaling, not old ads left running
EARLY_DAYS = 21     # products whose first ad is this recent are kept on a lower bar: the earliest signal
MAX_PRODUCT_PAGES = 300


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


def product_dataset():
    """Every tracked product from FreeSpyAds' open dataset (/data/products.csv, one download, updated daily):
    product, url, niche, stores, active_ads, new_ads_7d, first_ad_seen, median_price_usd."""
    import csv
    import io
    t = get('/data/products.csv')
    if not t.startswith('product,'):
        return {}
    found = {}
    for r in csv.DictReader(io.StringIO(t)):
        slug = r['url'].rstrip('/').rsplit('/', 1)[-1]
        first = r.get('first_ad_seen') or ''
        try:
            first_txt = dt.date.fromisoformat(first).strftime('%B %-d, %Y')
        except ValueError:
            first_txt = first
        found[slug] = {'slug': slug, 'name': r['product'], 'niche': r.get('niche') or '', 'lists': ['dataset'],
                       'stores': num(r['stores']), 'ads': num(r['active_ads']), 'new7d': num(r['new_ads_7d']),
                       'first_ad': first_txt, 'first_ad_iso': first,
                       'median': float(r['median_price_usd']) if r.get('median_price_usd') else 0}
    return found


def product_lists():
    """Product rows from the open dataset; if it can't be read, from the winning, new-product and niche lists."""
    found = product_dataset()
    if found:
        print(f'{len(found)} products in the FreeSpyAds dataset', file=sys.stderr)
        return found
    print('dataset unavailable: reading the list pages instead', file=sys.stderr)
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


def ad_library(q):
    """Facebook Ad Library search for the product's live US ads (public, no login): the 'Watch the ads' link."""
    return ('https://www.facebook.com/ads/library/?active_status=active&ad_type=all&country=US'
            '&search_type=keyword_unordered&q=' + urllib.parse.quote(q))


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
    m = re.search(r'href="(https://www\.facebook\.com/ads/library/[^"]+)"', t)
    out['ad_url'] = html.unescape(m.group(1)) if m else ''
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
    rows, failed = [], []
    pages = {}
    for st in shops.get('stores', []):
        pages[st['domain']] = get(f"/stores/{st['domain']}", tries=2)
        if not pages[st['domain']]:
            failed.append(st['domain'])
        time.sleep(0.5)
    if failed:  # 7 Dec: 4 store pages failed with 503 under load. Retry them once after a pause.
        time.sleep(30)
        for domain in failed:
            pages[domain] = get(f'/stores/{domain}', tries=3)
            time.sleep(1)
        print(f"store pages retried: {sum(1 for d in failed if pages[d])} of {len(failed)} loaded", file=sys.stderr)
    for st in shops.get('stores', []):
        domain = st['domain']
        t = pages.get(domain) or ''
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
                'source_page': f'{BASE}/stores/{domain}', 'ad_url': ad_library(domain),
            })
    print(f"{len(rows)} new tests from {len(shops.get('stores', []))} watched stores", file=sys.stderr)
    return rows


WATCH_PER_STORE = 12


def crawl(out):
    rows = []
    found = product_lists()
    today = dt.date.today()

    def early(p):
        try:
            return (today - dt.date.fromisoformat(p.get('first_ad_iso', ''))).days <= EARLY_DAYS
        except ValueError:
            return False
    keep = [p for p in found.values() if not SKIP_NICHE.search(p['niche']) and (
        (p.get('stores', 0) >= MIN_STORES and p.get('new7d', 0) >= MIN_NEW_7D)
        or (early(p) and p.get('stores', 0) >= 3 and p.get('new7d', 0) >= 10))]
    keep.sort(key=lambda p: -p['new7d'])
    for i, p in enumerate(keep):
        d = {}
        if i < MAX_PRODUCT_PAGES:  # the fastest-scaling ones get their product page (price, store link)
            d = product_page(p['slug'])
            time.sleep(0.3)
        med = d.get('median') or p.get('median', 0)
        signal = (f"US Facebook ads{' (NEW: first ad in the last 3 weeks)' if early(p) else ''}: {p['stores']} stores, {p['ads']:,} active ads, +{p['new7d']:,} new in 7 days, "
                  f"first ad {p['first_ad']}, longest ad {d.get('longest_days', 0)} days")
        rows.append({
            'asin': 'FS-' + p['slug'][:80], 'title': p['name'][:1].upper() + p['name'][1:],
            'url': d.get('store_url') or f"{BASE}/products/{p['slug']}", 'image_url': '',
            'price': f'${med:.2f}' if med else '', 'reviews': p['ads'], 'rating': None,
            'stores': p['stores'], 'new7d': p['new7d'], 'first_ad': p['first_ad'], 'early': early(p),
            'longest_ad_days': d.get('longest_days', 0), 'stores_top': d.get('stores_top', []),
            'signal': signal, 'category': f"FB ads: {p['niche']}", 'query': p['name'],
            'source': 'fb_ads_us', 'source_page': f"{BASE}/products/{p['slug']}",
            'ad_url': d.get('ad_url') or ad_library(p['name']),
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
            'ad_url': ad_library(s['domain']),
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


def store_photo(r):
    """The real product photo from a US store that advertises it (Shopify): the row's own store link, else a
    product search on the row's store and the product page's top stores. Needs open web access (10 Dec)."""
    want = [w for w in re.findall(r'[a-z0-9]+', (r.get('query') or r['title']).lower()) if len(w) > 2]

    def match(title):  # 60% of the name's words, compared on their first 5 letters (organiser = organizer)
        t = {w[:5] for w in re.findall(r'[a-z0-9]+', title.lower())}
        return want and sum(w[:5] in t for w in want) / len(want) >= 0.6

    def first_image(p):  # stores answer in several shapes: a link, or {"src"/"url": link}, or a list of either
        if not isinstance(p, dict):
            return ''
        for v in (p.get('image'), p.get('featured_image'), (p.get('images') or [None])[0]):
            if isinstance(v, dict):
                v = v.get('src') or v.get('url')
            if isinstance(v, str) and v:
                return ('https:' + v) if v.startswith('//') else v
        return ''
    url = r.get('url') or ''
    if '/products/' in url and 'freespyads.io' not in url:
        try:
            p = json.loads(get(url.split('?')[0] + '.json', tries=2) or '{}')
            p = (p.get('product') if isinstance(p, dict) else None) or {}
            if first_image(p):
                return first_image(p), url
        except ValueError:
            pass
    stores = ([r['store']] if r.get('store') else []) + list(r.get('stores_top') or [])
    if not stores and r.get('source_page'):
        stores = product_page(r['source_page'].rstrip('/').split('/')[-1]).get('stores_top', [])
    q = urllib.parse.quote(' '.join(want[:5]))
    for st in stores[:8]:
        try:
            res = json.loads(get(f'https://{st}/search/suggest.json?q={q}&resources%5Btype%5D=product&resources%5Blimit%5D=3', tries=1) or '{}')
            prods = res['resources']['results']['products']
            if not isinstance(prods, list):
                raise TypeError
        except (ValueError, KeyError, TypeError):
            try:  # no search endpoint: read the store's whole catalogue (small dropshipping stores)
                prods = json.loads(get(f'https://{st}/products.json?limit=250', tries=1) or '{}')
                prods = [p for p in (prods.get('products') or [] if isinstance(prods, dict) else []) if isinstance(p, dict)]
                for p in prods:
                    p['url'] = '/products/' + p.get('handle', '')
            except ValueError:
                continue
        for p in prods:
            if isinstance(p, dict) and match(p.get('title') or '') and first_image(p):
                return first_image(p), f"https://{st}{p.get('url', '').split('?')[0]}"
    return '', ''


def photos(pool_path, cand_path='data/candidates.json'):
    """FreeSpyAds has no product photos: take the top AliExpress result's photo for pool rows without one,
    and write it into the photo pool and the candidates file."""
    pool = json.load(open(pool_path))
    need = [r for r in pool if not r.get('image_url') and str(r.get('asin', '')).startswith('FS-')]
    if not need:
        print('no FreeSpyAds rows without a photo', file=sys.stderr)
        return
    # First the real photo from a store that sells it (exact product); AliExpress look-alikes only for the rest.
    img, src = {}, {}
    for r in need:
        try:
            im, at = store_photo(r)
        except Exception as e:  # one store's odd answer must not stop the photo step (20 Dec crash)
            print(f"store photo failed for {r.get('asin')}: {str(e)[:120]}", file=sys.stderr)
            im, at = '', ''
        if im:
            img[r['asin']], src[r['asin']] = im, f'the US store selling it ({at})'
    print(f'store photos for {len(img)} of {len(need)} FreeSpyAds rows', file=sys.stderr)
    # Long US product names often find nothing on AliExpress (7 Dec: 4 of 35 cards had no photo), so misses are
    # searched again with shorter words: the first 3 content words, then the last 2.
    filler = set('manual automatic electric portable mini smart new upgraded rechargeable and with for the of a an '
                 'in to 2pcs set pack premium professional'.split())

    def words(r):
        return [w for w in re.findall(r'[a-z0-9]+', (r.get('query') or r['title']).lower()) if w not in filler]
    tries = [lambda r: r.get('query') or r['title'], lambda r: ' '.join(words(r)[:3]), lambda r: ' '.join(words(r)[-2:])]
    for n, q in enumerate(tries):
        todo = [r for r in need if r['asin'] not in img and q(r).strip()]
        if not todo:
            break
        tmp, res_path = f'data/fs_photo_queries_{n}.json', f'data/fs_photo_ali_{n}.json'
        json.dump([{'id': r['asin'], 'query': q(r)} for r in todo], open(tmp, 'w'))
        subprocess.run(['node', 'scrapers/aliexpress_search.js', tmp, res_path], check=False)
        try:
            ali = json.load(open(res_path))
        except (FileNotFoundError, ValueError):
            ali = {}
        for k, v in ali.items():
            res = [x for x in v.get('results', []) if x.get('image')]
            if res:
                img.setdefault(k, re.sub(r'_\.avif$', '', res[0]['image']))
    for path, rows in ((pool_path, pool), (cand_path, None)):
        rows = rows if rows is not None else json.load(open(path))
        for r in rows:
            if r.get('asin') in img and not r.get('image_url'):
                r['image_url'] = img[r['asin']]
                r['image_from'] = src.get(r['asin'], 'AliExpress search (similar product)')
        json.dump(rows, open(path, 'w'), ensure_ascii=False)
    print(f'photos for {len(img)} of {len(need)} FreeSpyAds rows', file=sys.stderr)


def stores(cand_path='data/candidates.json', judged_path='data/judged.json', decisions_dir='', out='data/store_rank.json'):
    """Rank the stores behind today's Facebook-ads products by how well their products fit Fedshi, so the watch list
    keeps the stores worth following. Per product a store advertises (top 10 stores of each product page, or the
    store itself for new-store and watched-store rows):
      +1 it passed the hard rules (it is in candidates.json)
      +2 the judge kept it with every score 3 or more, -0.5 the judge rejected it (an x code)
      +5 Ahmed requested it on the review page, -1 he skipped it (decisions_dir = the out_dir of the decisions list)
    Writes data/store_rank.json and prints the top stores not yet on the watch list."""
    import glob
    import os
    from collections import defaultdict
    cands = json.load(open(cand_path))
    try:
        judged = json.load(open(judged_path))
    except (FileNotFoundError, ValueError):
        judged = {}
    decided = {}
    for f in glob.glob(os.path.join(decisions_dir, '**', '*.json'), recursive=True) if decisions_dir else []:
        try:
            d = json.load(open(f))
        except ValueError:
            continue
        d = d.get('data', d)
        if d.get('by') != 'auto':  # auto-requests (10 Dec) are the filter's own picks, not Ahmed's
            decided[os.path.basename(f)[:-5]] = d.get('status', '')
    score, why = defaultdict(float), defaultdict(list)
    for r in cands:
        asin = str(r.get('asin', ''))
        if not asin.startswith('FS-'):
            continue
        doms = r.get('stores_top') or ([r['store']] if r.get('store') else [])
        j = judged.get(asin) or {}
        pts = 1.0
        if j:
            if j.get('x'):
                pts -= 0.5
            elif min(j.get(k, 0) for k in ('wow', 'mass', 'open', 'video')) >= 3:
                pts += 2
        st = decided.get(re.sub(r'[^a-z0-9_\-.]', '-', asin.lower())[:120], '')
        if st in ('requested', 'approved', 'request'):
            pts += 5
        elif st in ('rejected', 'skipped'):
            pts -= 1
        for k, dom in enumerate(doms):
            w = pts * (1.0 if k < 3 else 0.6)  # the top advertisers of a product count more
            score[dom] += w
            why[dom].append(r['title'])
    try:
        watched = {x['domain'] for x in json.load(open('data/shops.json' if os.path.exists('data/shops.json') else 'shops.json'))['stores']}
    except (FileNotFoundError, ValueError, KeyError):
        watched = set()
    rank = [{'domain': d, 'score': round(v, 1), 'products': len(why[d]), 'examples': why[d][:6], 'watched': d in watched}
            for d, v in sorted(score.items(), key=lambda kv: -kv[1])]
    json.dump(rank, open(out, 'w'), ensure_ascii=False, indent=1)
    # Only stores whose FreeSpyAds page loads can be watched (the very biggest advertisers' pages time out).
    new = []
    for r in [r for r in rank if not r['watched']][:25]:
        r['page_ok'] = '<tr>' in get(f"/stores/{r['domain']}", tries=1)
        time.sleep(0.5)
        if r['page_ok']:
            new.append(r)
        if len(new) >= 10:
            break
    json.dump(rank, open(out, 'w'), ensure_ascii=False, indent=1)
    print(f'{len(rank)} stores ranked -> {out}. Best stores not yet watched (page loads; add these to meta/shops):',
          file=sys.stderr)
    for r in new:
        print(f"  {r['score']:6.1f}  {r['domain']:28} {r['products']:3} products, e.g. {', '.join(r['examples'][:3])}",
              file=sys.stderr)


if __name__ == '__main__':
    {'crawl': crawl, 'photos': photos, 'stores': stores}[sys.argv[1]](*sys.argv[2:])
