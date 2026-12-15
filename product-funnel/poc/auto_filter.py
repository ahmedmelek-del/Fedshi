"""Automatic filter: every crawled item gets a recorded decision (pass or reject, with a reason).

Stages, in order:
  1. rules    prefilter.py (hard rules)                       -> data/rule_rejects.json
  2. catalog  already sold by Fedshi, or its product type keeps failing ghost tests
  3. judge    Claude scores every remaining item (data/judged.json, written in the daily run)
  4. decide   quality floor (open, weak scores, photo), then rank the rest -> pass / reject with a reason code

Commands (run from product-funnel/poc):
  python3 auto_filter.py catalog              # download the Fedshi catalog snapshot -> data/catalog.json
  python3 auto_filter.py match                # stage 2 on data/candidates.json -> data/judge_queue.json
  python3 auto_filter.py sheets [size]        # compact judge sheets -> data/judge/sheet_NN.txt (one line per item)
  python3 auto_filter.py decide [n] [sample]  # stage 4 -> data/auto_decisions.json, data/passes.json (top n),
                                              #   data/shadow_rejects.json (a few rejects for Ahmed to check)
  python3 auto_filter.py log <batch-date>     # write every decision to sourcing_candidates in Supabase
  python3 auto_filter.py human <items-dir> <decisions-dir>   # Ahmed's page decisions -> Supabase

  python3 auto_filter.py stats                # coverage of the last crawl + agreement with Ahmed (JSON)

Supabase calls go to the token-checked funnel functions (they open nothing else). The daily run reads the
funnel key from Ahmed's private area of the review page database (ArtifactData get, collection
data/users/me, doc funnel, field token) and passes it in the SOURCING_TOKEN environment variable.
The key expires on the date in the same doc; a new one is issued with public.sourcing_issue_token().
"""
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
MIN_BATCH = 0            # no forced fill: a thin day gives a smaller batch (run marked partial), not weak items
# Quality floor under the ranking (Ahmed, 15 Dec: weak items were getting through). Items below it are rejected
# outright; only what clears it is ranked.
OPEN_MIN = 3             # open 1-2 = already common in Iraq, his top skip reason -> reject 'saturated'
MAX_WEAK = 1             # two or more of wow/mass/open/video below PASS_MIN -> reject 'weak'
LOOK_MIN = 3             # photo look 1-2 = looks cheap -> reject 'low_value'
PHOTO_POOL = 100         # this many top-ranked items get the photo check
AUTO_PASS = False        # PAUSED (Ahmed, 15 Dec): the batch is still ranked and shown, but nothing is marked as an
                         # automatic pass; it's held for Ahmed. Set True to let the filter pass items again.
JUDGE_REASON = [('open', 'saturated', 'already common in Iraq'),
                ('wow', 'no_wow', 'no wow or problem solved'),
                ('mass', 'niche', 'too niche for mass market'),
                ('video', 'weak_proof', 'hard to show in a video ad')]
VETO = {'bulky': 'too big or heavy for air freight', 'kids_toy': 'kids toy, not clearly trending',
        'low_value': 'low perceived value', 'shown': 'already shown on the page',
        'consumable': 'consumable or refill', 'sized': 'sized item', 'not_product': 'not a physical product',
        'cosmetic': 'cosmetic or regulated', 'device_specific': 'fits only one device or model'}
WEIGHTS = {'wow': 25, 'mass': 20, 'open': 20, 'video': 15}


def rpc(name, payload):
    """POST to a funnel function; the payload goes through a file so it never hits the command line."""
    token = os.environ.get('SOURCING_TOKEN', '')
    if not token:
        print(f'{name}: skipped, SOURCING_TOKEN is not set (no Supabase access this run)')
        return None
    with open('data/.rpc_body.json', 'w') as f:
        json.dump(payload, f, ensure_ascii=False)
    out = subprocess.run(['curl', '-s', '-S', '-f', '-m', '120', '-X', 'POST', SUPABASE + name,
                          '-H', f'apikey: {PUBLISHABLE_KEY}', '-H', 'Content-Type: application/json',
                          '-H', f'X-Sourcing-Token: {token}',
                          '--data-binary', '@data/.rpc_body.json'], capture_output=True, text=True)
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
                f.write(f"{r['asin']} | {r['title'][:110]} | ${r.get('usd') or '?'} | {r.get('reviews') or 0} reviews"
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


def decide(n=50, sample=5):
    """Rank every judged item and take the best n (at least MIN_BATCH): scores rank, they don't gate.
    Hard rejects (`x`) and a failed photo check still reject outright."""
    collect()
    queue = json.load(open('data/judge_queue.json'))
    judged = json.load(open('data/judged.json'))
    photo = _photo_answers()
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
        why = (j.get('why') or '') + (f" Photo: {ph['note']}" if ph.get('note') else '')
        row = {**r, 'product_type': j.get('type') or r.get('product_type'), 'scores': scores, 'score': round(score),
               'photo_look': ph.get('look'), 'weak': [k for k, _, _ in low]}
        look = int(ph['look']) if ph.get('look') else None
        if veto:
            row.update(auto_decision='reject', reason_code=veto,
                       reason=f"{VETO.get(veto, veto.replace('_', ' '))}. {why}")
        elif scores['open'] < OPEN_MIN:
            row.update(auto_decision='reject', reason_code='saturated',
                       reason=f"Below the floor: already common in Iraq (open {scores['open']}/5). {why}")
        elif len(low) > MAX_WEAK:
            row.update(auto_decision='reject', reason_code='weak',
                       reason=f"Below the floor: weak on {', '.join(k for k, _, _ in low)}. {why}")
        elif look is not None and look < LOOK_MIN:
            row.update(auto_decision='reject', reason_code='low_value',
                       reason=f"Below the floor: looks cheap in the photo (look {look}/5). {why}")
        else:
            k, code, text = min(low, key=lambda x: scores[x[0]]) if low else (None, 'below_cut', '')
            row.update(auto_decision='candidate', reason_code=code,
                       reason=(f"{text} ({k} {scores[k]}/5). " if k else '') + why)
        out.append(row)
    ranked = sorted([r for r in out if r['auto_decision'] == 'candidate'], key=lambda r: -r['score'])
    # One item per product type (lanes: up to max_per_type), best first.
    best, eligible = {}, []
    for r in ranked:
        t = (r.get('product_type') or '').lower()
        lane = lanes.by_id(r.get('lane')) if r.get('lane') else None
        if len(best.get(t, [])) >= (lane['max_per_type'] if lane else 1):
            r.update(auto_decision='reject', reason_code='duplicate',
                     reason=f"Same product type as a better pick ({best[t][0]}). " + r['reason'])
        else:
            best.setdefault(t, []).append(r['title'][:40])
            eligible.append(r)
    n = max(int(n), MIN_BATCH)
    if photo:  # final ranking: every pick needs a photo answer; unchecked items can't make the batch
        for r in eligible:
            if not r.get('photo_look'):
                r.update(auto_decision='reject', reason_code='no_photo_check',
                         reason='No photo check, so it cannot make the batch. ' + r['reason'])
        eligible = [r for r in eligible if r.get('photo_look')]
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
                r['reason'] = ('Meets every score. ' if not r['weak'] else f"In today's top {n}; weak on {', '.join(r['weak'])}. ") + r['reason']
                if AUTO_PASS:
                    r['auto_decision'] = 'pass'
                else:  # paused: shown to Ahmed, but not recorded as the filter's pass
                    r.update(auto_decision='hold', reason_code='auto_pass_paused',
                             reason='Automatic pass paused; Ahmed decides. ' + r['reason'])
            else:
                r['auto_decision'] = 'reject'
                r['reason'] = f"Ranked below today's top {n}. " + r['reason']
    passes.sort(key=lambda r: -r['score'])
    rejects = [r for r in out if r['auto_decision'] == 'reject']
    json.dump(out, open('data/auto_decisions.json', 'w'), ensure_ascii=False)
    json.dump(passes, open('data/passes.json', 'w'), indent=1, ensure_ascii=False)
    json.dump(eligible[:PHOTO_POOL], open('data/photo_pool.json', 'w'), ensure_ascii=False)
    random.seed(len(out))
    json.dump(random.sample(rejects, min(int(sample), len(rejects))), open('data/shadow_rejects.json', 'w'),
              indent=1, ensure_ascii=False)
    for lane in lanes.running():
        print(f"lane {lane['name']}: {sum(1 for r in out if r.get('lane') == lane['id'])} judged, "
              f"{sum(1 for r in passes if r.get('lane') == lane['id'])} in the batch")
    strong = sum(1 for r in passes if not r['weak'])
    floor = {c: sum(1 for r in out if r['reason_code'] == c) for c in ('saturated', 'weak', 'low_value', 'no_photo_check')}
    print('below the floor: ' + ', '.join(f'{c} {k}' for c, k in floor.items()))
    if len(passes) < int(n):
        print(f'only {len(passes)} items clear the floor (target {n}): publish them and mark the run partial; '
              'do not add weak items to fill the count.')
    if not AUTO_PASS:
        print('AUTO PASS PAUSED: the batch is held for Ahmed (auto_decision "hold"), nothing is passed automatically.')
    print(f"ranked {len(out)} judged items: batch of {len(passes)} ({strong} meet every score), {len(rejects)} rejected, "
          f"{missing} not judged. {'Photo answers used for ' + str(len(photo)) + ' items. ' if photo else ''}"
          f"-> data/passes.json, data/photo_pool.json (top {min(PHOTO_POOL, len(eligible))} for the photo check)")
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
        if not status:
            continue
        rows.append({'external_id': doc.upper(), 'decision': status, 'reasons': d.get('reasons') or [],
                     'decided_at': d.get('at') or d.get('decided_at'),
                     'item_request_id': (d.get('sent') or {}).get('id'), 'shown_on': batch_of.get(doc)})
    r = rpc('sourcing_decide', {'rows': rows}) if rows else None
    n = r['updated'] if r else 0
    print(f'human decisions: {len(rows)} read, {n} matched in sourcing_candidates')


def stats():
    r = rpc('sourcing_stats', {})
    if r is not None:
        print(json.dumps(r))


if __name__ == '__main__':
    cmd, *args = sys.argv[1:] or ['help']
    {'catalog': catalog, 'match': match, 'sheets': sheets, 'decide': decide, 'photos': photos, 'log': log, 'human': human,
     'stats': stats}.get(
        cmd, lambda *a: print(__doc__))(*args)
