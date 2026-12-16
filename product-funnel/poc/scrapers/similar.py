"""More like this: products similar to the ones Ahmed requested recently (Ahmed, 9 Dec).

For every item requested in the last LIKED_DAYS days:
  - US Facebook ads: FreeSpyAds products whose names share the item's distinctive words (rare words weigh more),
    with at least 2 stores advertising them.
  - Amazon UAE and Saudi: a search for the item's main words (what already sells next door).
Each row says which request it is like, so the judge can compare. Same row shape as the other sources.

Usage (from product-funnel/poc):
  python3 -I scrapers/similar.py <dump_dir> data/raw/similar.json
<dump_dir> holds the review page's `items/` and `decisions/` documents, as saved by ArtifactData with `out_dir`
(the same dump the daily run makes in step 1).
"""
import datetime as dt
import glob
import json
import math
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(__file__))
import freespyads as F  # noqa: E402

LIKED_DAYS = 21
PER_ITEM_FB = 4          # FreeSpyAds look-alikes per requested item
MAX_SEARCHES = int(os.environ.get('MAX_SEARCHES', 8))  # Amazon Gulf searches per run (16 Dec: 25 took 25+ min when Amazon throttles)
PER_SEARCH = 8           # results kept per search, most reviewed first
GENERIC = set('''portable mini smart new upgraded rechargeable electric automatic manual premium professional
2pcs pcs set pack kit for with and the of a an in to on by from 1 2 3 4 5 6 tool tools device holder pro max plus
home kids adults women men car usb led wireless magnetic'''.split())


def words(t):
    return [w for w in re.findall(r'[a-z]+', t.lower()) if len(w) > 2 and w not in GENERIC]


def load(dump, coll):
    out = {}
    for f in glob.glob(os.path.join(dump, coll, '*.json')):
        d = json.load(open(f))
        out[os.path.basename(f)[:-5]] = d.get('data', d)
    return out


def liked_items(dump):
    items, dec = load(dump, 'items'), load(dump, 'decisions')
    since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=LIKED_DAYS)).isoformat()
    liked = [items[k] | {'id': k} for k, d in dec.items()
             if d.get('status') == 'approved' and d.get('by') != 'auto' and (d.get('at') or '') >= since and k in items]
    # Real winners (ghost test passed or purchase order raised; data/outcomes.json from auto_filter.py outcomes) are
    # the best seeds of all, whatever their age: they go first.
    try:
        wins = [o['item'] for o in json.load(open('data/outcomes.json')) if o.get('outcome') in ('win', 'passed_test')]
    except (FileNotFoundError, ValueError):
        wins = []
    have = {it['id'] for it in liked}
    liked = [items[k] | {'id': k} for k in wins if k in items and k not in have] + liked
    shown = {re.sub(r'[^a-z0-9]+', ' ', (it.get('name') or '').lower()).strip() for it in items.values()}
    return liked, shown


def main(dump, out):
    liked, shown = liked_items(dump)
    rows = []
    if not liked:
        json.dump(rows, open(out, 'w'))
        print('no recent requests: nothing to search', file=sys.stderr)
        return
    # 1. FreeSpyAds look-alikes, by shared distinctive words.
    ds = F.product_dataset()
    df = {}
    for p in ds.values():
        for w in set(words(p['name'])):
            df[w] = df.get(w, 0) + 1
    idf = {w: math.log(len(ds) / n) for w, n in df.items()}
    seen = set()
    for it in liked:
        mine = set(words(it['name'] + ' ' + (it.get('title') or '')))
        if not mine:
            continue
        cands = []
        for p in ds.values():
            if p['stores'] < 2 or p['slug'] in seen:
                continue
            common = mine & set(words(p['name']))
            if not common:
                continue
            sim = sum(idf.get(w, 0) for w in common) / max(sum(idf.get(w, 0) for w in mine), 1e-9)
            name_key = re.sub(r'[^a-z0-9]+', ' ', p['name'].lower()).strip()
            if sim >= 0.35 and name_key not in shown:
                cands.append((sim, p))
        cands.sort(key=lambda x: (-x[0], -x[1]['new7d']))
        for sim, p in cands[:PER_ITEM_FB]:
            seen.add(p['slug'])
            rows.append({
                'asin': 'FS-' + p['slug'][:80], 'title': p['name'][:1].upper() + p['name'][1:],
                'url': f"{F.BASE}/products/{p['slug']}", 'image_url': '',
                'price': f"${p['median']:.2f}" if p['median'] else '', 'reviews': p['ads'], 'rating': None,
                'stores': p['stores'], 'new7d': p['new7d'], 'first_ad': p['first_ad'],
                'signal': (f"LIKE \"{it['name']}\" (Ahmed requested it): US Facebook ads, {p['stores']} stores, "
                           f"{p['ads']:,} active ads, +{p['new7d']:,} new in 7 days, first ad {p['first_ad']}"),
                'category': f"FB ads: {p['niche']}", 'query': p['name'], 'like': it['name'],
                'source': 'similar_fb', 'ad_url': F.ad_library(p['name']),
            })
    # 2. Amazon UAE and Saudi searches for each requested item's main words.
    queries = []
    for it in sorted(liked, key=lambda x: x.get('batch', ''), reverse=True):
        q = ' '.join(words(it['name'])[:3])
        if q and q not in queries:
            queries.append(q)
    queries = queries[:MAX_SEARCHES]
    for host, cc in (('www.amazon.ae', 'ae'), ('www.amazon.sa', 'sa')):
        tmp = f'data/raw/similar_{cc}.json'
        subprocess.run(['node', 'scrapers/amazon_search.js', tmp, *queries],
                       env={**os.environ, 'HOST': host, 'SOURCE': f'amazon_{cc}_similar'}, check=False)
        try:
            found = json.load(open(tmp))
        except (FileNotFoundError, ValueError):
            found = []
        by_q = {}
        for r in found:  # the most-reviewed results of each search: proof that it sells next door
            by_q.setdefault(r.get('query'), []).append(r)
        found = [r for g in by_q.values() for r in sorted(g, key=lambda r: -(r.get('reviews') or 0))[:PER_SEARCH]]
        for r in found:
            src = next((it for it in liked if ' '.join(words(it['name'])[:3]) == r.get('query')), None)
            r['source'] = f'amazon_{cc}_similar'
            if src:
                r['like'] = src['name']
                r['signal'] = f"LIKE \"{src['name']}\" (Ahmed requested it): Amazon {cc.upper()} search result"
            rows.append(r)
    json.dump(rows, open(out, 'w'), ensure_ascii=False, indent=1)
    print(f"{len(rows)} similar products for {len(liked)} recent requests "
          f"({sum(r['source'] == 'similar_fb' for r in rows)} from Facebook ads, {len(queries)} Gulf searches) -> {out}",
          file=sys.stderr)


if __name__ == '__main__':
    main(*sys.argv[1:3])
