"""Three Apify sources (Ahmed, 17 Dec: more reliable sources with better items). Needs the Apify token, saved by
Ahmed as a network secret for api.apify.com on the Fedshi environment; the proxy adds it, so nothing here holds a key.
Without it every call answers 401: the run reports "Apify key not saved" and carries on.

  ig    Instagram posts on Arabic COD / "useful products" hashtags (apify/instagram-hashtag-scraper).
        Gulf and Iraqi shops selling through reels; Ahmed's own Instagram finds are his best source (89% requested).
        Candidates: product posts with real engagement in the last 30 days (source ig_hashtag). The accounts behind
        them go to data/raw/ig_accounts.json so the run can add good shops to meta/shops.
  tiktok  TikTok videos on "useful products" hashtags, Arabic and English (clockworks/tiktok-hashtag-scraper).
        Early trend signal with a demo video (source tiktok_video). Videos under 50k plays are dropped.
  meta  Meta Ad Library, active ads with Arabic cash-on-delivery words (apify/facebook-ads-scraper).
        Saudi / UAE / Kuwait ads that have run 14+ days or in 3+ copies are proven: they become candidates
        (source meta_ads_<cc>). Iraq ads are NOT candidates: they are what competitors already sell, so they go to
        data/raw/iraq_ads_meta.json in the meta/iraq_ads row format and the run adds them to the saturation list.

Usage (from product-funnel/poc): python3 -I scrapers/apify_sources.py ig|tiktok|meta <out.json>
Each call caps its own spend with maxTotalChargeUsd (CAP_USD below), about $0.30-0.60 a day for all three.
"""
import datetime as dt
import hashlib
import json
import os
import re
import sys
import urllib.parse
import urllib.request

CAP_USD = {'ig': 0.25, 'tiktok': 0.25, 'meta': 0.3}
DAY = dt.date.today().toordinal()

IG_TAGS = ['الدفع_عند_الاستلام', 'منتجات_مفيدة', 'متجر_الكتروني', 'توصيل_لكل_العراق', 'منتجات_ذكية',
           'ادوات_منزلية', 'اكسسوارات_سيارات', 'متجر_اونلاين', 'عروض_العراق', 'منتجات_المطبخ',
           'توصيل_لجميع_المحافظات', 'هدايا_مميزة']
TT_TAGS = ['منتجات_مفيدة', 'مشتريات_علي_اكسبريس', 'ترند_العراق', 'منتجات_ذكية', 'اختراعات',
           'tiktokmademebuyit', 'amazonfinds', 'gadgets', 'coolgadgets', 'homegadgets', 'kitchengadgets', 'cargadgets']
META_WORDS = ['الدفع عند الاستلام', 'توصيل مجاني', 'اطلب الان', 'عرض خاص', 'منتج مميز', 'خصم']
META_COUNTRIES = ['IQ', 'SA', 'AE', 'KW']


def rotate(lst, n):
    return [lst[(DAY * n + k) % len(lst)] for k in range(min(n, len(lst)))]


def _api(path, body=None, timeout=90):
    req = urllib.request.Request('https://api.apify.com/v2/' + path, method='POST' if body is not None else 'GET',
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={'Content-Type': 'application/json', 'Authorization': 'Bearer dummy'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def run_actor(actor, body, cap, max_wait=900):
    """Start the actor, wait for it (up to max_wait s; a 280 s synchronous call timed out on 16 Dec), return its
    dataset items. maxTotalChargeUsd caps the spend of this run. The proxy adds the Apify token."""
    import time
    try:
        run = _api(f'acts/{actor}/runs?maxTotalChargeUsd={cap}&waitForFinish=60', body)['data']
        t0 = time.time()
        while run.get('status') in ('READY', 'RUNNING') and time.time() - t0 < max_wait:
            run = _api(f"actor-runs/{run['id']}?waitForFinish=60")['data']
        if run.get('status') not in ('SUCCEEDED', 'TIMED-OUT', 'ABORTED', 'RUNNING'):
            print(f"Apify {actor}: run {run.get('status')}", file=sys.stderr)
        # Partial results are still useful when a run hit its spend cap or the wait ran out.
        items = _api(f"datasets/{run['defaultDatasetId']}/items?clean=true&format=json", timeout=120)
        return items if isinstance(items, list) else []
    except Exception as e:  # 401 = no key on the environment
        print(f'Apify {actor}: {str(e)[:160]}', file=sys.stderr)
        return []


def when(v):
    """ISO string or unix seconds -> aware datetime, or None."""
    if v in (None, ''):
        return None
    try:
        if isinstance(v, (int, float)) or str(v).isdigit():
            return dt.datetime.fromtimestamp(int(v), dt.timezone.utc)
        return dt.datetime.fromisoformat(str(v).replace('Z', '+00:00'))
    except (ValueError, OverflowError, OSError):
        return None


def first_line(text, n=140):
    text = re.sub(r'#\S+|@\S+|https?://\S+', ' ', text or '')
    line = next((l.strip() for l in text.splitlines() if len(l.strip()) > 8), text.strip())
    return re.sub(r'\s+', ' ', line)[:n]


NOW = dt.datetime.now(dt.timezone.utc)


def ig(out):
    tags = rotate(IG_TAGS, 4)
    posts = run_actor('apify~instagram-hashtag-scraper',
                      {'hashtags': tags, 'resultsType': 'posts', 'resultsLimit': 30}, CAP_USD['ig'])
    rows, accounts = {}, {}
    for p in posts:
        t = when(p.get('timestamp'))
        if not t or (NOW - t).days > 30 or not p.get('caption'):
            continue
        likes, plays = int(p.get('likesCount') or 0), int(p.get('videoPlayCount') or p.get('videoViewCount') or 0)
        user = p.get('ownerUsername') or ''
        a = accounts.setdefault(user, {'username': user, 'name': p.get('ownerFullName') or '', 'posts': 0,
                                       'best_likes': 0, 'best_plays': 0, 'examples': []})
        a['posts'] += 1
        a['best_likes'], a['best_plays'] = max(a['best_likes'], likes), max(a['best_plays'], plays)
        if len(a['examples']) < 3:
            a['examples'].append(p.get('url'))
        if likes < 100 and plays < 20000:
            continue
        key = f"IG{p.get('shortCode') or p.get('id')}"
        rows[key] = {
            'asin': key, 'title': first_line(p['caption']), 'caption': (p['caption'] or '')[:600],
            'url': p.get('url') or '', 'image_url': p.get('displayUrl') or '', 'price': '',
            'reviews': likes, 'plays': plays, 'account': user,
            'signal': f"Instagram #{' #'.join(tags)}: @{user}, {likes:,} likes" + (f", {plays:,} plays" if plays else '')
                      + f", posted {t.date()}",
            'category': 'Instagram hashtag', 'source': 'ig_hashtag',
        }
    json.dump(list(rows.values()), open(out, 'w'), indent=1, ensure_ascii=False)
    acc = sorted(accounts.values(), key=lambda a: (-a['posts'], -a['best_likes']))
    json.dump(acc, open(os.path.join(os.path.dirname(out) or '.', 'ig_accounts.json'), 'w'), indent=1,
              ensure_ascii=False)
    print(f"Apify Instagram: {len(posts)} posts on #{', #'.join(tags)} -> {len(rows)} candidates, "
          f"{len(accounts)} accounts", file=sys.stderr)


def tiktok(out):
    tags = rotate(TT_TAGS, 4)
    vids = run_actor('clockworks~tiktok-hashtag-scraper', {'hashtags': tags, 'resultsPerPage': 30},
                     CAP_USD['tiktok'])
    rows = {}
    for v in vids:
        t = when(v.get('createTimeISO') or v.get('createTime'))
        plays = int(v.get('playCount') or 0)
        if not t or (NOW - t).days > 45 or plays < 50000 or not v.get('text'):
            continue
        author = (v.get('authorMeta') or {}).get('name') or ''
        key = f"TV{v.get('id')}"
        rows[key] = {
            'asin': key, 'title': first_line(v['text']), 'caption': v['text'][:600],
            'url': v.get('webVideoUrl') or '', 'video': v.get('webVideoUrl') or '',
            'image_url': (v.get('videoMeta') or {}).get('coverUrl') or '', 'price': '',
            'reviews': int(v.get('diggCount') or 0), 'plays': plays, 'shares': int(v.get('shareCount') or 0),
            'account': author,
            'signal': f"TikTok video: {plays:,} plays, {int(v.get('diggCount') or 0):,} likes, "
                      f"{int(v.get('shareCount') or 0):,} shares, posted {t.date()} by @{author}",
            'category': 'TikTok hashtag', 'source': 'tiktok_video',
        }
    json.dump(list(rows.values()), open(out, 'w'), indent=1, ensure_ascii=False)
    print(f"Apify TikTok videos: {len(vids)} on #{', #'.join(tags)} -> {len(rows)} with 50k+ plays",
          file=sys.stderr)


def ad_url(cc, q):
    return ('https://www.facebook.com/ads/library/?' + urllib.parse.urlencode({
        'active_status': 'active', 'ad_type': 'all', 'country': cc, 'q': q, 'search_type': 'keyword_unordered',
        'media_type': 'all'}))


def g(d, *keys):
    """First present key, camelCase or snake_case."""
    for k in keys:
        if d.get(k) not in (None, ''):
            return d[k]
    return None


def meta(out):
    words = rotate(META_WORDS, 2)
    # One call per country (Iraq separate): the country of each ad is then known even if the answer doesn't say it.
    ads = []
    for cc in META_COUNTRIES:
        urls = [{'url': ad_url(cc, w)} for w in words]
        ads += [(cc, a) for a in run_actor('apify~facebook-ads-scraper', {'startUrls': urls, 'resultsLimit': 25},
                                           round(CAP_USD['meta'] / len(META_COUNTRIES), 3))]
    rows, iraq = {}, {}
    for cc, a in ads:
        snap = g(a, 'snapshot') or {}
        cards = snap.get('cards') or []
        c0 = cards[0] if cards else {}
        title = g(snap, 'title') or g(c0, 'title') or ''
        body = g(snap.get('body') or {}, 'text') if isinstance(snap.get('body'), dict) else (snap.get('body') or '')
        body = body or g(c0, 'body') or ''
        name = first_line(title if len(title or '') > 8 else body)
        if not name:
            continue
        imgs = snap.get('images') or c0 and [c0] or []
        img = next((g(i, 'originalImageUrl', 'original_image_url', 'resizedImageUrl', 'resized_image_url')
                    for i in imgs if isinstance(i, dict)), '') or ''
        vids = snap.get('videos') or []
        if not img and vids:
            img = g(vids[0], 'videoPreviewImageUrl', 'video_preview_image_url') or ''
        start = when(g(a, 'startDate', 'start_date', 'startDateFormatted'))
        days = (NOW - start).days if start else 0
        copies = int(g(a, 'collationCount', 'collation_count') or 1)
        page = g(a, 'pageName', 'page_name') or g(snap, 'pageName', 'page_name') or ''
        link = g(snap, 'linkUrl', 'link_url') or g(c0, 'linkUrl', 'link_url') or ''
        src_url = a.get('url') or a.get('inputUrl') or ''
        if cc == 'IQ':
            k = ' '.join(sorted(set(re.findall(r'\w{3,}', name.lower())))[:60])
            r = iraq.setdefault(k, [name, set(), str(start.date()) if start else '', 'meta_ads'])
            r[1].add(page)
            continue
        if days < 14 and copies < 3:
            continue
        key = f"MA{g(a, 'adArchiveID', 'adArchiveId', 'ad_archive_id') or hashlib.md5(name.encode()).hexdigest()[:12]}"
        rows[key] = {
            'asin': key, 'title': name, 'caption': (body or '')[:600], 'url': link or src_url,
            'ad_url': f"https://www.facebook.com/ads/library/?id={key[2:]}", 'image_url': img, 'price': '',
            'reviews': copies, 'days': days, 'account': page,
            'signal': f"Meta ads {cc}: {page}, running {days} days, {copies} copies (Arabic COD ad)",
            'category': f'Meta ads {cc}', 'source': f'meta_ads_{cc.lower()}', 'gulf': True,
        }
    json.dump(list(rows.values()), open(out, 'w'), indent=1, ensure_ascii=False)
    iq = [[r[0], len(r[1]), r[2], r[3]] for r in iraq.values()]
    json.dump(iq, open(os.path.join(os.path.dirname(out) or '.', 'iraq_ads_meta.json'), 'w'), ensure_ascii=False)
    print(f"Apify Meta ads: {len(ads)} ads ({', '.join(words)} in {', '.join(META_COUNTRIES)}) -> "
          f"{len(rows)} proven Gulf candidates, {len(iq)} Iraq products for the saturation list", file=sys.stderr)


if __name__ == '__main__':
    {'ig': ig, 'tiktok': tiktok, 'meta': meta}[sys.argv[1]](sys.argv[2])
