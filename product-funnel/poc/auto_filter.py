"""Automatic filter: every crawled item gets a recorded decision (pass or reject, with a reason).

Stages, in order:
  1. rules    prefilter.py (hard rules)                       -> data/rule_rejects.json
  2. catalog  already sold by Fedshi, or its product type keeps failing ghost tests
  3. judge    Claude scores every remaining item (data/judged.json, written in the daily run)
  4. decide   thresholds on the judge scores -> pass / reject with a reason code

Commands (run from product-funnel/poc):
  python3 auto_filter.py catalog              # download the Fedshi catalog snapshot -> data/catalog.json
  python3 auto_filter.py match                # stage 2 on data/candidates.json -> data/judge_queue.json
  python3 auto_filter.py sheets [size]        # compact judge sheets -> data/judge/sheet_NN.txt (one line per item)
  python3 auto_filter.py decide [n|all] [sample]  # stage 4 -> data/auto_decisions.json, data/passes.json (every
                                              #   floor pass, or the top n when a number is given),
                                              #   data/shadow_rejects.json (a few rejects for Ahmed to check)
  python3 auto_filter.py log <batch-date>     # write every decision to sourcing_candidates in Supabase
  python3 auto_filter.py human <items-dir> <decisions-dir>   # Ahmed's page decisions -> Supabase

  python3 auto_filter.py stats                # coverage of the last crawl + agreement with Ahmed (JSON)

Supabase calls go to the token-checked funnel functions (they open nothing else). The daily run reads the
funnel key from Ahmed's private area of the review page database (ArtifactData get, collection
data/users/me, doc funnel) with out_dir ~/.fedshi, which saves it as KEY_FILE below; this script reads the key
from that file itself, so the run never types, prints or passes it. (SOURCING_TOKEN still works for manual runs.)
The key expires on the date in the same doc; a new one is issued with public.sourcing_issue_token().
"""
import datetime as dt
import json
import os
import random
import re
import subprocess
import sys

import lanes
from prefilter import tokens

SUPABASE = 'https://rndbaaladvmgpbsecxba.supabase.co/rest/v1/rpc/'
PUBLISHABLE_KEY = 'sb_publishable_LIxScKDbumZJE62PSvVC9A_LMl6Txut'  # public key, safe to keep in the repo

SATURATED_MATCH = 0.75   # share of a Fedshi item's name words found in the title (same product)
TYPE_MATCH = 0.5         # enough to borrow the product type and its ghost-test record
FAILED_TYPE_TESTS = 3    # a type with at least this many tests and no pass is rejected
SATURATED_SELLERS = 8    # same product already sold by this many Iraqi sellers/pages -> rejected as saturated
PASS_MIN = 3             # a score below this costs ranking points and becomes the reason if the item misses the cut
WEAK_PENALTY = 8         # ranking points lost per judge score below PASS_MIN
MIN_BATCH = 0            # Ahmed, 9 Dec: fewer but better. No filling to a count on weak days
MUST_PASS = ('wow', 'mass', 'open')  # quality floor (his top skip reasons: saturated, niche, no wow)
FLOOR = {'wow': 4, 'mass': 3, 'open': 3}  # Ahmed, 16 Dec: wow 4+ (request rate fell to 8%; wow+open 4+ passed 0 of 987)
PHOTO_POOL = None        # Ahmed, 12 Dec (no cap): every eligible item gets the photo check
SAME_PRODUCT = 0.75      # share of shared title words that makes two candidates the same product
JUDGE_REASON = [('open', 'saturated', 'already common in Iraq'),
                ('wow', 'no_wow', 'no wow or problem solved'),
                ('mass', 'niche', 'too niche for mass market'),
                ('video', 'weak_proof', 'hard to show in a video ad')]
VETO = {'bulky': 'too big or heavy for air freight', 'kids_toy': 'kids toy, not clearly trending',
        'low_value': 'low perceived value', 'shown': 'already shown on the page',
        'consumable': 'consumable or refill', 'sized': 'sized item', 'not_product': 'not a physical product',
        'cosmetic': 'cosmetic or regulated', 'device_specific': 'fits only one device or model',
        'culture': 'not for Iraq (culture, law, climate or US-only use)',
        'saturated': 'already common in Iraq (Miswag)'}
NO_CAP = ('all', 'none', '0', '')


def same_product(a, b):
    """Two candidates are the same product when most of their identifying title words match (Ahmed, 12 Dec:
    duplicates are compared by product, not by product type)."""
    ta = {w for w in tokens(a) if w not in GENERIC} or set(tokens(a))
    tb = {w for w in tokens(b) if w not in GENERIC} or set(tokens(b))
    if len(ta) < 2 or len(tb) < 2:
        return False
    return len(ta & tb) / min(len(ta), len(tb)) >= SAME_PRODUCT
WEIGHTS = {'wow': 25, 'mass': 20, 'open': 20, 'video': 15}


KEY_FILE = os.path.expanduser('~/.fedshi/data/users/me/funnel.json')  # old account: written by ArtifactData get (out_dir ~/.fedshi)
KEY_TXT = os.path.expanduser('~/.fedshi/funnel.txt')  # new account: copy of the db_get as_file answer for data/users/<id>/funnel


def funnel_key():
    """The Supabase funnel key: from KEY_FILE (daily run) or SOURCING_TOKEN (manual runs). Never printed."""
    if os.environ.get('SOURCING_TOKEN'):
        return os.environ['SOURCING_TOKEN']
    try:
        return json.load(open(KEY_FILE)).get('token', '')
    except (FileNotFoundError, ValueError):
        pass
    # New account (16 Dec): db_get with as_file saves the doc as notice + JSON lines; the run copies it to KEY_TXT.
    try:
        m = re.search(r'"token"\s*:\s*"([0-9a-f]{20,})"', open(KEY_TXT).read())
        return m.group(1) if m else ''
    except FileNotFoundError:
        return ''


def rpc(name, payload):
    """POST to a funnel function; the payload goes through a file so it never hits the command line."""
    token = funnel_key()
    if not token:
        print(f'{name}: skipped, no funnel key in {KEY_TXT} or {KEY_FILE} (no Supabase access this run)')
        return None
    with open('data/.rpc_body.json', 'w') as f:
        json.dump(payload, f, ensure_ascii=False)
    # The key header goes through a private file too, so it is not on the command line.
    hdr = os.path.expanduser('~/.fedshi/.header')
    os.makedirs(os.path.dirname(hdr), mode=0o700, exist_ok=True)
    fd = os.open(hdr, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f:
        f.write(f'X-Sourcing-Token: {token}\n')
    try:
        out = subprocess.run(['curl', '-s', '-S', '-f', '-m', '120', '-X', 'POST', SUPABASE + name,
                              '-H', f'apikey: {PUBLISHABLE_KEY}', '-H', 'Content-Type: application/json',
                              '-H', f'@{hdr}',
                              '--data-binary', '@data/.rpc_body.json'], capture_output=True, text=True)
    finally:
        os.remove(hdr)
    if out.returncode:
        sys.exit(f'{name} failed: {out.stderr.strip()} (the run token may have expired; issue a new one)')
    return json.loads(out.stdout)


def catalog():
    d = rpc('sourcing_catalog', {})
    if d is None:
        return
    json.dump(d, open('data/catalog.json', 'w'), ensure_ascii=False)
    # Arabic competitor names, one per line, for the judge to read.
    with open('data/competitors.txt', 'w') as f:
        for c in d['competitors']:
            f.write(f"{c['name']} | {c.get('price') or ''} IQD\n")
    print(f"catalog: {len(d['items'])} Fedshi items, {len(d['competitors'])} competitor items")


# Words too generic to identify a product: a match needs 2+ shared words outside this list.
GENERIC = set('smart pro max plus wireless usb led light lights lamp electric electronic rechargeable portable mini '
              'automatic digital holder stand set kit tool tools home car kitchen bag box cover case outdoor indoor '
              'black white christmas gift premium professional heavy duty multi function functional new'.split())


def best_match(tk, index, items):
    tk = {w for w in tk if w not in GENERIC} or tk
    hits = {}
    for w in tk:
        for i in index.get(w, ()):
            hits[i] = hits.get(i, 0) + 1
    best, score = None, 0.0
    for i, n in hits.items():
        s = n / max(1, len({w for w in items[i]['tk'] if w not in GENERIC}) or len(items[i]['tk']))
        if n >= 2 and s > score:
            best, score = i, s
    return best, score


def match():
    try:
        cat = json.load(open('data/catalog.json'))['items']
    except FileNotFoundError:
        print('WARNING: no data/catalog.json, so the Fedshi catalog check is skipped today')
        cat = []
    items = [{**c, 'tk': tokens(c['name'] or '')} for c in cat]
    items = [c for c in items if len(c['tk']) >= 2]
    index = {}
    for i, c in enumerate(items):
        for w in c['tk']:
            index.setdefault(w, []).append(i)
    queue, rejects = [], []
    for r in json.load(open('data/candidates.json')):
        i, s = best_match(tokens(r['title']), index, items)
        m = items[i] if i is not None else None
        info = {}
        if m and s >= TYPE_MATCH:
            info = {'product_type': m['type'], 'matched_item_fid': m['fid'], 'matched_item_name': m['name'],
                    'match_score': round(s, 2), 'type_items': m['type_items'], 'type_tests': m['type_tests'],
                    'type_passed': m['type_passed']}
            if m.get('market') and s >= SATURATED_MATCH:  # Iraq market check of the SAME product (pricing service);
                info['market'] = {**m['market'], 'same': True}  # word-overlap "similar" matches are too noisy to use
        row = {**r, **info}
        if m and s >= SATURATED_MATCH:
            row['fedshi_status'] = m.get('status') or ('requested' if m.get('source') == 'requested' else 'suggested')
        if m and s >= SATURATED_MATCH and (m.get('status') == 'testing' or m.get('source') == 'requested'):
            # Already in Fedshi's pipeline (being tested, or already requested): a second request duplicates work.
            # Items that already PASSED stay in: re-sourcing a winner from China is a cost-down opportunity.
            rejects.append({**row, 'reason_code': 'in_pipeline',
                            'reason': f"Already in Fedshi's pipeline: {m['name']} ({row['fedshi_status']})"})
        elif m and s >= SATURATED_MATCH and (m.get('market') or {}).get('sellers', 0) >= SATURATED_SELLERS:
            mk = m['market']
            rejects.append({**row, 'reason_code': 'saturated',
                            'reason': f"Already common in Iraq: {mk['sellers']} Iraqi sellers of {m['name']}"
                                      f" (median {int(mk['median_iqd'] or 0):,} IQD, checked {mk['checked']})"})
        elif m and s >= SATURATED_MATCH and m['type_tests'] >= FAILED_TYPE_TESTS and m['type_passed'] == 0:
            rejects.append({**row, 'reason_code': 'failed_before',
                            'reason': f"{m['type']}: 0 of {m['type_tests']} ghost tests passed"})
        else:
            queue.append(row)
    json.dump(queue, open('data/judge_queue.json', 'w'), indent=1, ensure_ascii=False)
    json.dump(rejects, open('data/catalog_rejects.json', 'w'), ensure_ascii=False)
    print(f'catalog check: {len(rejects)} rejected ({sum(r["reason_code"] == "in_pipeline" for r in rejects)} already in '
          f"Fedshi's pipeline), {len(queue)} go to the judge, {sum(r.get('fedshi_status') == 'passed' for r in queue)} of them "
          f'already passed a Fedshi test (cost-down candidates) -> data/judge_queue.json')


def sheets(size=150):
    """Split the judge queue into short sheets: one line per item, with the catalog hint, so the judge
    can score every item cheaply. The judge answers with data/judge/answer_NN.json for each sheet."""
    os.makedirs('data/judge', exist_ok=True)
    q = json.load(open('data/judge_queue.json'))
    size = int(size)
    for k in range(0, len(q), size):
        with open(f'data/judge/sheet_{k // size:02d}.txt', 'w') as f:
            for r in q[k:k + size]:
                hint = {'passed': " | FEDSHI WINNER: same product passed a ghost test, China cost-down candidate",
                        'failed': " | same product FAILED a Fedshi ghost test before",
                        'suggested': " | a local supplier already offers this in Iraq"}.get(r.get('fedshi_status'), '')
                mk = r.get('market')
                if mk:
                    hint += (f" | IRAQ MARKET ({'same product' if mk['same'] else 'similar product'}): {mk['sellers']} sellers"
                             f"{', median ' + format(int(mk['median_iqd']), ',') + ' IQD' if mk.get('median_iqd') else ''}"
                             f"{', ' + str(mk['ads']) + ' Meta ads' if mk.get('ads') else ''}")
                if r.get('product_type'):
                    hint += (f" | like Fedshi '{r['matched_item_name']}' ({r['match_score']:.0%}); type "
                            f"{r['product_type']}: {r['type_items']} items, {r['type_passed']}/{r['type_tests']} tests passed")
                if r.get('lane'):
                    hint += f" | NEW-CATEGORY TRIAL: {lanes.by_id(r['lane'])['name']}"
                if r.get('caption') and r.get('caption')[:100] != r['title'][:100]:
                    # Instagram / TikTok / Meta-ads posts (17 Dec): the title is only the post's first line.
                    hint += " | post: " + re.sub(r'\s+', ' ', r['caption'])[:220]
                f.write(f"{r['asin']} | {r['title'][:110]} | ${r.get('usd') or '?'} | {r.get('signal') or str(r.get('reviews') or 0) + ' reviews'}"
                        f"{' | season ' + r['season'] if r.get('season') else ''}{hint}\n")
    print(f'{len(q)} items in {(len(q) + size - 1) // size} sheets -> data/judge/')


def collect():
    """Merge data/judge/answer_*.json into data/judged.json."""
    import glob
    out = {}
    for p in sorted(glob.glob('data/judge/answer_*.json')):
        out.update(json.load(open(p)))
    json.dump(out, open('data/judged.json', 'w'), ensure_ascii=False)
    return out


def _photo_answers():
    try:
        return json.load(open('data/judge/photo_answer.json'))
    except FileNotFoundError:
        return {}


def decide(n='all', sample=5):
    """Rank every judged item. Ahmed, 12 Dec: no cap, so every item on the quality floor passes unless a number n is
    given. Hard rejects (`x`) and a failed photo check still reject outright. Duplicates are compared by product:
    only the same product as a better pick is dropped (the judge's `same` field, or matching title words); a new
    item in a product type that is already in the batch still passes."""
    collect()
    queue = json.load(open('data/judge_queue.json'))
    judged = json.load(open('data/judged.json'))
    photo = _photo_answers()
    try:  # Miswag check (scrapers/iraq_market.py), run on the photo pool after the first ranking
        iraq = json.load(open('data/iraq_market.json'))
    except (FileNotFoundError, ValueError):
        iraq = {}
    out, missing = [], 0
    for r in queue:
        j = judged.get(r['asin'])
        if not j:
            missing += 1
            continue
        scores = {k: int(j.get(k, 0)) for k in WEIGHTS}
        low = [(k, code, text) for k, code, text in JUDGE_REASON if scores[k] < PASS_MIN]
        ph = photo.get(r['asin']) or {}
        veto = j.get('x') or ph.get('x')
        score = (sum(WEIGHTS[k] * v / 5 for k, v in scores.items())
                 + min(r.get('reviews') or 0, 1000) / 1000 * 10 + (5 if r.get('season') else 0)
                 + 5 * (len(r.get('sources') or []) > 1)
                 - WEAK_PENALTY * len(low))
        if ph.get('look'):  # perceived value from the photo, 1-5: -10 .. +10
            score += (int(ph['look']) - 3) * 5
        iq = iraq.get(r['asin'])
        if iq and r.get('source') != 'inbox':
            if iq['sellers'] >= 4 or iq['matches'] >= 8:
                veto = veto or 'saturated'
            elif iq['sellers'] >= 2:
                score -= 8 * (iq['sellers'] - 1)
        why = ((j.get('why') or '') + (f" Photo: {ph['note']}" if ph.get('note') else '')
               + (f" Miswag: {iq['matches']} listings from {iq['sellers']} sellers"
                  + (f", from {iq['min_iqd']:,} IQD" if iq.get('min_iqd') else '') + '.' if iq else ''))
        row = {**r, 'product_type': j.get('type') or r.get('product_type'), 'scores': scores, 'score': round(score),
               'photo_look': ph.get('look'), 'weak': [k for k, _, _ in low]}
        if veto:
            row.update(auto_decision='reject', reason_code=veto,
                       reason=f"{VETO.get(veto, veto.replace('_', ' '))}. {why}")
        else:
            k, code, text = min(low, key=lambda x: scores[x[0]]) if low else (None, 'below_cut', '')
            row.update(auto_decision='candidate', reason_code=code,
                       reason=(f"{text} ({k} {scores[k]}/5). " if k else '') + why)
        out.append(row)
    ranked = sorted([r for r in out if r['auto_decision'] == 'candidate'], key=lambda r: -r['score'])
    # One item per product, best first. The judge marks a line that is the same product as another with
    # "same": "<asin>"; matching title words catch the rest. Other items of the same type still pass.
    kept, eligible = [], []
    for r in ranked:
        dup = next((k for k in kept if k['asin'] == (judged.get(r['asin']) or {}).get('same')
                    or same_product(r['title'], k['title'])), None)
        if dup and r.get('source') != 'inbox':
            r.update(auto_decision='reject', reason_code='duplicate',
                     reason=f"Same product as a better pick ({dup['title'][:40]}). " + r['reason'])
        elif r.get('source') != 'inbox' and any(r['scores'][k] < FLOOR[k] for k in MUST_PASS):
            weak = [k for k in MUST_PASS if r['scores'][k] < FLOOR[k]]
            r.update(auto_decision='reject', reason_code='below_floor',
                     reason=f"Below the quality floor ({', '.join(f'{k} {r['scores'][k]}/5' for k in weak)}). " + r['reason'])
        else:
            kept.append(r)
            eligible.append(r)
    n = len(eligible) if str(n).lower() in NO_CAP else max(int(n), MIN_BATCH)
    # Each running lane reserves its quota; the rest is filled by rank.
    passes, taken = [], set()
    for lane in lanes.running():
        mine = [r for r in eligible if r.get('lane') == lane['id']][:lane['quota']]
        passes += mine
        taken |= {r['asin'] for r in mine}
    passes += [r for r in eligible if r['asin'] not in taken][:max(0, n - len(passes))]
    taken = {r['asin'] for r in passes}
    for r in out:
        if r['auto_decision'] == 'candidate':
            if r['asin'] in taken:
                r['auto_decision'] = 'pass'
                r['reason'] = ('Meets every score. ' if not r['weak'] else f"Passed; weak on {', '.join(r['weak'])}. ") + r['reason']
            else:
                r['auto_decision'] = 'reject'
                r['reason'] = f"Ranked below today's top {n}. " + r['reason']
    passes.sort(key=lambda r: -r['score'])
    rejects = [r for r in out if r['auto_decision'] == 'reject']
    json.dump(out, open('data/auto_decisions.json', 'w'), ensure_ascii=False)
    json.dump(passes, open('data/passes.json', 'w'), indent=1, ensure_ascii=False)
    pool = eligible if PHOTO_POOL is None else eligible[:PHOTO_POOL]
    json.dump(pool, open('data/photo_pool.json', 'w'), ensure_ascii=False)
    random.seed(len(out))
    json.dump(random.sample(rejects, min(int(sample), len(rejects))), open('data/shadow_rejects.json', 'w'),
              indent=1, ensure_ascii=False)
    for lane in lanes.running():
        print(f"lane {lane['name']}: {sum(1 for r in out if r.get('lane') == lane['id'])} judged, "
              f"{sum(1 for r in passes if r.get('lane') == lane['id'])} in the batch")
    strong = sum(1 for r in passes if not r['weak'])
    print(f"ranked {len(out)} judged items: batch of {len(passes)} ({strong} meet every score), {len(rejects)} rejected, "
          f"{missing} not judged. {'Photo answers used for ' + str(len(photo)) + ' items. ' if photo else ''}"
          f"-> data/passes.json, data/photo_pool.json ({len(pool)} for the photo check)")
    if missing:
        print('WARNING: every queued item must be judged for the source to count as exhausted.')


def photos(per_sheet=20):
    """Contact sheets of the photo pool: numbered product photos with their ids, for the judge to look at.
    The judge answers data/judge/photo_answer.json: {"<asin>": {"look": 1-5, "note": "...", "x": "low_value"?}}."""
    import html
    pool = json.load(open('data/photo_pool.json'))
    os.makedirs('data/judge/photos', exist_ok=True)
    per_sheet = int(per_sheet)
    sheets = []
    for k in range(0, len(pool), per_sheet):
        cells = ''.join(
            f'<figure><img src="{html.escape((r.get("image_url") or r.get("image") or "").replace("images-eu.ssl-images-amazon.com", "m.media-amazon.com"))}">'
            f'<figcaption><b>{r["asin"]}</b> {html.escape(r["title"][:60])}</figcaption></figure>'
            for r in pool[k:k + per_sheet])
        page = ('<html><body style="margin:0;font:13px sans-serif;display:grid;grid-template-columns:repeat(5,1fr);gap:6px;'
                'padding:6px;background:#fff">' + cells.replace('<figure>', '<figure style="margin:0;border:1px solid #ddd;'
                'padding:4px">').replace('<img ', '<img style="width:100%;height:220px;object-fit:contain" ')
                + '</body></html>')
        path = f'data/judge/photos/sheet_{k // per_sheet:02d}.html'
        open(path, 'w').write(page)
        sheets.append(path)
    shots = subprocess.run(['node', '-e', """
const { chromium } = require('playwright');
(async () => { const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1400, height: 1200 } });
  for (const f of process.argv.slice(1)) { await p.goto('file://' + require('path').resolve(f), { waitUntil: 'networkidle' }).catch(() => {});
    await p.screenshot({ path: f.replace('.html', '.png'), fullPage: true }); }
  await b.close(); })();""", *sheets], capture_output=True, text=True)
    print(f"{len(pool)} photos on {len(sheets)} contact sheets -> " + ', '.join(s.replace('.html', '.png') for s in sheets)
          + (f" (errors: {shots.stderr[:200]})" if shots.returncode else ''))


def _row(r, batch, stage, decision, code, detail):
    return {'external_id': r.get('asin') or r.get('id'), 'title': r['title'], 'url': r.get('url'),
            'image_url': r.get('image_url') or r.get('image'), 'sources': r.get('sources') or [r.get('source')],
            'price_usd': r.get('usd'), 'reviews': r.get('reviews'), 'season': r.get('season'), 'batch': batch,
            'stage': stage, 'auto_decision': decision, 'reason_code': code, 'reason_detail': detail,
            **{k: r.get(k) for k in ('product_type', 'matched_item_fid', 'matched_item_name', 'match_score',
                                     'type_items', 'type_tests', 'type_passed', 'scores', 'score')}}


def slug(s):
    return re.sub(r'[^a-z0-9]+', '_', s.lower()).strip('_')


def log(batch):
    rows = []
    for r in json.load(open('data/rule_rejects.json')):
        rows.append(_row(r, batch, 'rules', 'reject', 'rule_' + slug(r['reason'])[:40], r['reason']))
    for r in json.load(open('data/catalog_rejects.json')):
        rows.append(_row(r, batch, 'catalog', 'reject', r['reason_code'], r['reason']))
    judged = set()
    for r in json.load(open('data/auto_decisions.json')):
        judged.add(r['asin'])
        rows.append(_row(r, batch, 'judge', r['auto_decision'], r['reason_code'], r['reason']))
    for r in json.load(open('data/judge_queue.json')):  # queued but not judged: logged as undecided
        if r['asin'] not in judged:
            rows.append(_row(r, batch, 'judge', None, None, 'not judged yet'))
    shown = set()
    try:
        shown = {s['id'] for s in json.load(open('shortlist.json'))}
    except FileNotFoundError:
        pass
    for x in rows:
        if x['external_id'] in shown:
            x['shown_on'] = batch
    rows = [x for x in rows if x['external_id'] and x['title']]
    json.dump(rows, open('data/decision_log.json', 'w'), ensure_ascii=False)  # kept even when Supabase is unreachable
    done = 0
    for i in range(0, len(rows), 500):
        r = rpc('sourcing_log', {'rows': rows[i:i + 500]})
        if r is None:
            break
        done += r['upserted']
    by = {}
    for x in rows:
        by[(x['stage'], x['auto_decision'])] = by.get((x['stage'], x['auto_decision']), 0) + 1
    print(f'logged {done} items to sourcing_candidates: ' + ', '.join(f'{s}/{d} {n}' for (s, d), n in sorted(by.items(), key=str)))


def human(items_dir, decisions_dir):
    """Send Ahmed's Request/Later/Skip taps (from the review page) to Supabase for the agreement check."""
    import glob
    import os
    batch_of, shown = {}, []
    for p in glob.glob(os.path.join(items_dir, '*.json')):
        d = json.load(open(p))
        d = d.get('data') or d
        doc = os.path.basename(p)[:-5]
        batch_of[doc] = d.get('batch')
        # Items shown before the automatic filter existed: add them so their decisions can be compared later.
        shown.append({'external_id': doc.upper(), 'title': d.get('name') or doc, 'url': d.get('source_url') or d.get('amazon_url'),
                      'image_url': d.get('image_src'), 'sources': [d.get('source') or 'review_page'],
                      'batch': d.get('batch'), 'shown_on': d.get('batch'), 'stage': 'shown',
                      'auto_decision': d.get('auto_decision'), 'reason_code': d.get('auto_reason_code'),
                      'scores': {k: d.get(k) for k in ('wow', 'mass', 'open', 'video')}, 'score': d.get('score')})
    for i in range(0, len(shown), 500):
        rpc('sourcing_log', {'rows': shown[i:i + 500]})
    rows = []
    for p in glob.glob(os.path.join(decisions_dir, '*.json')):
        d = json.load(open(p))
        d = d.get('data') or d
        doc = os.path.basename(p)[:-5]
        status = d.get('status') or d.get('decision')
        if not status or d.get('by') == 'auto':  # auto-requests are the filter's picks, not Ahmed's (until he changes them)
            continue
        rows.append({'external_id': doc.upper(), 'decision': status, 'reasons': d.get('reasons') or [],
                     'decided_at': d.get('at') or d.get('decided_at'),
                     'item_request_id': (d.get('sent') or {}).get('request_id') or (d.get('sent') or {}).get('id'), 'shown_on': batch_of.get(doc)})
    r = rpc('sourcing_decide', {'rows': rows}) if rows else None
    n = r['updated'] if r else 0
    print(f'human decisions: {len(rows)} read, {n} matched in sourcing_candidates')


def stats():
    r = rpc('sourcing_stats', {})
    if r is not None:
        print(json.dumps(r))


def request(items_dir='out/seed/items', out='out/seed/requests.json'):
    """Ahmed (10 Dec): send every item that passes the filter as an International Request, the same request the
    review page's Send button makes (same duplicate key, so tapping Send later finds it). Landed range = the card's
    Iraq price / 3, +-15%; the page's default range when there is no price. Writes the decision docs to create.
    Ahmed, 12 Dec: a card whose only photo is still an ad frame (no matching AliExpress listing, no store or
    TikTok Shop photo) is not sent. It stays on the review page, and Ahmed can send it with the Send button."""
    import product_photo
    rows, docs, held = [], {}, []
    for f in sorted(os.listdir(items_dir)):
        d = json.load(open(os.path.join(items_dir, f)))
        doc_id = f[:-5]
        if d.get('auto_decision') != 'pass':
            continue
        if not (d.get('image_src') or '').startswith('http') or product_photo.is_ad_frame(
                {'image_url': d.get('image_src') or '', 'source': d.get('source') or ''}):
            held.append(d['name'][:60])
            continue
        landed = int(d.get('iraq_price_iqd') or 0) / 3
        lo, hi = (int(round(landed * 0.85, -2)), int(round(landed * 1.15, -2))) if landed else (11700, 25000)
        key = f"funnel:{doc_id}:{d.get('week', '')}"
        rows.append({'key': key, 'name': d['name'][:200], 'image_url': d.get('image_src') or '', 'min_iqd': lo,
                     'max_iqd': hi, 'proof': f"Product funnel {d.get('week', '')} · {d.get('source', '')} · "
                                             f"{d.get('amazon_url') or d.get('source_url') or ''} · auto-requested (filter pass)"})
        docs[key] = (doc_id, d['name'][:200], lo, hi)
    if held:
        print(f"held on the review page (only an ad frame, no clear product photo): {len(held)}: {'; '.join(held)}")
    if not rows:
        print('no passing items to request')
        return
    res = rpc('sourcing_request', {'rows': rows})
    if res is None:
        return
    # Ahmed, 11 Dec: a request that already existed keeps the card's current (checked) photo, never an ad frame.
    old = {r['key'] for r in res.get('requests', []) if r.get('created') is False}
    request_photos([x for x in rows if x['key'] in old])
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    writes = []
    skipped = [docs[r['key']][1] for r in res.get('requests', []) if r.get('skipped')]
    for r in res.get('requests', []):
        if r.get('skipped'):
            continue
        doc_id, name, lo, hi = docs[r['key']]
        writes.append({'op': 'set', 'collection': 'decisions', 'doc_id': doc_id, 'data': {
            'status': 'approved', 'reasons': [], 'note': 'Auto-requested by the daily run (filter pass)', 'auto': True,
            'at': now, 'by': 'auto', 'sent': {'request_id': r['id'], 'ticket_id': r.get('ticket_id') or '', 'at': now,
                                              'already_existed': not r['created'], 'name': name, 'min': lo, 'max': hi,
                                              'quality': 'medium', 'ship': 'air'}}})
    json.dump(writes, open(out, 'w'), ensure_ascii=False, indent=1)
    made = sum(bool(r.get('created')) for r in res.get('requests', []))
    print(f'requests: {made} new, {len(writes) - made} already there, {len(skipped)} not sent (no photo: '
          f'{"; ".join(skipped)}); decision writes in {out}')


def request_photos(rows):
    """Correct the photo of funnel requests still pending review (funnel function sourcing_request_photo).
    Ad-frame photos are never sent: product_photo.py decides the card photo first."""
    import product_photo
    rows = [{'key': r['key'], 'image_url': r['image_url']} for r in rows
            if r.get('image_url', '').startswith('http') and not product_photo.is_ad_frame({'image_url': r['image_url']})]
    if not rows:
        return
    res = rpc('sourcing_request_photo', {'rows': rows[:60]})
    if res:
        up = [p.get('ticket_id') for p in res.get('photos', []) if p.get('updated')]
        print(f"request photos updated: {len(up)} ({', '.join(up)})" if up else 'request photos: all already current')


def outcomes(out='data/outcomes.json'):
    """What happened to every funnel request downstream (buyer suggestions, ghost tests, purchase orders):
    the strongest signal there is. Saves the list and prints win rates by source."""
    d = rpc('sourcing_outcomes', {})
    if d is None:
        return
    json.dump(d, open(out, 'w'), ensure_ascii=False, indent=1)
    done = [o for o in d if o['outcome'] in ('win', 'passed_test', 'test_failed')]
    by = {}
    for o in done:
        src = re.sub(r'_(top|new_releases|bestsellers|lane|season|similar)$', '', o['source'] or '?')
        w = by.setdefault(src, [0, 0])
        w[0] += o['outcome'] != 'test_failed'
        w[1] += 1
    print(f"outcomes: {len(d)} requests, {len(done)} tested: "
          f"{sum(o['outcome'] != 'test_failed' for o in done)} won or passed, {sum(o['outcome'] == 'test_failed' for o in done)} failed")
    for src, (w, n) in sorted(by.items(), key=lambda x: -x[1][1]):
        print(f'  {src}: {w} of {n} tested won')
    print('  wins: ' + '; '.join(f"{o['name']} ({o['orders']} orders, ROAS {o['roas']})" for o in done if o['outcome'] != 'test_failed'))
    print('  fails: ' + '; '.join(f"{o['name']} ({o['orders']} orders, ROAS {o['roas']})" for o in done if o['outcome'] == 'test_failed'))


if __name__ == '__main__':
    cmd, *args = sys.argv[1:] or ['help']
    {'catalog': catalog, 'match': match, 'sheets': sheets, 'decide': decide, 'photos': photos, 'log': log, 'human': human,
     'stats': stats, 'request': request, 'outcomes': outcomes}.get(
        cmd, lambda *a: print(__doc__))(*args)
