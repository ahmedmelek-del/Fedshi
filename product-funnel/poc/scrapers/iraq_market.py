"""Is it already common in Iraq? Search Miswag for each item in the photo pool (Ahmed, 9 Dec: his top skip reason
is "already common in Iraq").

A Miswag result counts as the same product when its title holds every word of the judge's product type (or, for a
long type, all but one). The result per item goes into data/iraq_market.json, which `auto_filter.py decide` reads:
  4+ different sellers, or 8+ matching listings -> reject as saturated (inbox items excepted)
  2-3 sellers           -> ranking penalty
Usage (after the first `auto_filter.py decide`): python3 -I scrapers/iraq_market.py data/photo_pool.json
"""
import json
import os
import re
import subprocess
import sys

STOP = set('for with and the of a an to in on by set pack pcs new'.split())  # keep 'electric', 'smart': they make it new


def words(t):
    return [w for w in re.findall(r'[a-z]+', (t or '').lower()) if len(w) > 2 and w not in STOP]


def same(qw, title):
    t = set(re.findall(r'[a-z]+', title.lower()))
    hit = sum(1 for w in qw if w in t or (w.endswith('s') and w[:-1] in t) or w + 's' in t)
    return hit >= (len(qw) if len(qw) <= 3 else len(qw) - 1)


def main(pool_path, out='data/iraq_market.json'):
    pool = json.load(open(pool_path))
    jobs = []
    for r in pool:
        q = ' '.join(words(r.get('product_type') or r.get('title'))[:4])
        if q:
            jobs.append({'id': r['asin'], 'query': q})
    os.makedirs('data/raw', exist_ok=True)
    json.dump(jobs, open('data/raw/miswag_in.json', 'w'))
    subprocess.run(['node', 'scrapers/miswag_search.js', 'data/raw/miswag_in.json', 'data/raw/miswag.json'], check=False)
    try:
        raw = json.load(open('data/raw/miswag.json'))
    except (FileNotFoundError, ValueError):
        raw = {}
    res, failed = {}, 0
    for j in jobs:
        x = raw.get(j['id']) or {}
        if 'results' not in x:
            failed += 1
            continue
        qw = words(j['query'])
        m = [r for r in x['results'] if same(qw, r['title'])]
        sellers = sorted({r['seller'] for r in m if r['seller']})
        res[j['id']] = {'query': j['query'], 'matches': len(m), 'sellers': len(sellers),
                        'min_iqd': min((r['iqd'] for r in m if r['iqd']), default=0),
                        'examples': [f"{r['title'][:60]} ({r['iqd']:,} IQD, {r['seller']})" for r in m[:3]]}
    json.dump(res, open(out, 'w'), ensure_ascii=False, indent=1)
    sat = sum(1 for v in res.values() if v['sellers'] >= 4 or v['matches'] >= 8)
    print(f'Miswag: {len(res)} items checked, {sat} sold by 4+ sellers (saturated), '
          f'{sum(1 for v in res.values() if 2 <= v["sellers"] <= 3)} by 2-3, {failed} searches failed -> {out}',
          file=sys.stderr)


if __name__ == '__main__':
    main(*sys.argv[1:])
