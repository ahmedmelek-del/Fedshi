"""Clear product photos for cards whose photo is an ad video frame (AdSpyre thumbnails, Facebook/Instagram ad frames).

Ahmed, 11 Dec: ad frames (hands, a model, a closed box) don't show the product. Every such card gets an AliExpress
listing photo of the same product, checked by eye; the ad frame stays only when no listing shows the same product.
seed.py refuses to run while a ranked row still has an unchecked ad-frame photo, so this step can't be skipped.

    python3 product_photo.py find          # out/ranked.csv -> AliExpress search, data/judge/photo_fix/sheet_NN.jpg
    (look at every sheet; write data/judge/photo_fix/answer.json {"<row id>": 0 | 1 | 2 | null})
    python3 product_photo.py apply         # out/ranked.csv: image_url = the picked listing photo, ad frame kept
"""
import csv
import json
import os
import re
import subprocess
import sys

AD_HOSTS = ('cdn.digitaladgate.com', 'fbcdn.net', 'facebook.com', 'cdninstagram.com', 'scontent', 'tiktokcdn')
DIR = 'data/judge/photo_fix'
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36'


def is_ad_frame(row):
    u = row.get('image_url') or ''
    if any(h in u for h in AD_HOSTS):
        return True
    return str(row.get('source', '')).startswith('adspyre') and 'aliexpress' not in u


def clean(u):
    """AliExpress image links carry a size/format suffix (….jpg_480x480q75.jpg_.avif); the bare file is the full photo."""
    u = 'https:' + u if u.startswith('//') else u
    return re.sub(r'\.(jpe?g|png|webp)_[^/]*$', r'.\1', u)


def rid(row):
    return (row.get('asin') or row.get('id') or row.get('name', '')).strip()


def load():
    rows = list(csv.DictReader(open('out/ranked.csv')))
    return rows, list(rows[0].keys()) if rows else []


def get(url, path, referer='https://www.aliexpress.com/'):
    r = subprocess.run(['curl', '-sL', '-f', '-m', '25', '-A', UA, '-e', referer, '-o', path, url])
    return r.returncode == 0 and os.path.exists(path) and os.path.getsize(path) > 1000


def find():
    from PIL import Image, ImageDraw
    rows, _ = load()
    todo = [r for r in rows if is_ad_frame(r) and r.get('photo_checked') != '1']
    os.makedirs(DIR + '/img', exist_ok=True)
    if not todo:
        json.dump({}, open(DIR + '/candidates.json', 'w'))
        print('product_photo: no ad-frame photos to replace')
        return
    q = [{'id': rid(r), 'query': (r.get('query') or r['name'])[:80]} for r in todo]
    json.dump(q, open(DIR + '/queries.json', 'w'))
    subprocess.run(['node', 'scrapers/aliexpress_search.js', DIR + '/queries.json', DIR + '/ali.json'])
    ali = json.load(open(DIR + '/ali.json')) if os.path.exists(DIR + '/ali.json') else {}
    cands = {}
    for r in todo:
        k = rid(r)
        res = (ali.get(k) or {}).get('results') or []
        own = (r.get('ali_url') or '').split('/item/')[-1].split('.')[0]
        res = sorted(res, key=lambda x: own not in x['url'])[:3]  # the card's own AliExpress match first
        cands[k] = [{'image': clean(x['image']), 'url': x['url'], 'title': x['title'][:80]} for x in res]
        safe = re.sub(r'[^A-Za-z0-9_-]', '_', k)[:80]
        get(r['image_url'], f'{DIR}/img/{safe}_ad.jpg', referer='https://www.facebook.com/') if r.get('image_url') else None
        for i, c in enumerate(cands[k]):
            get(c['image'], f'{DIR}/img/{safe}_{i}.jpg')
    json.dump(cands, open(DIR + '/candidates.json', 'w'), indent=1)
    # Contact sheets: name | ad frame | candidates 0, 1, 2
    W, per = 170, 12
    for s in range(0, len(todo), per):
        part = todo[s:s + per]
        sheet = Image.new('RGB', (230 + 4 * W, len(part) * W), 'white')
        d = ImageDraw.Draw(sheet)
        for j, r in enumerate(part):
            k = rid(r)
            safe = re.sub(r'[^A-Za-z0-9_-]', '_', k)[:80]
            y = j * W
            d.line([0, y, sheet.width, y], fill='gray')
            d.text((4, y + 4), f'{k[:30]}', fill='black')
            d.text((4, y + 20), r['name'][:34], fill='black')
            for col, tag in enumerate(['ad', '0', '1', '2']):
                x = 230 + col * W
                d.text((x + 4, y + W - 14), 'AD FRAME' if tag == 'ad' else f'#{tag}', fill='red')
                try:
                    im = Image.open(f'{DIR}/img/{safe}_{tag}.jpg').convert('RGB')
                    im.thumbnail((W - 8, W - 20))
                    sheet.paste(im, (x + 2, y + 2))
                except Exception:
                    d.text((x + 40, y + 70), '-', fill='gray')
        sheet.save(f'{DIR}/sheet_{s // per:02d}.jpg', quality=80)
    print(f'product_photo: {len(todo)} ad-frame photos, sheets in {DIR}/sheet_NN.jpg. Look at each row and write '
          f'{DIR}/answer.json {{"<id>": 0|1|2|null}} (null = no listing shows the same product).')


def apply():
    rows, fields = load()
    cands = json.load(open(DIR + '/candidates.json'))
    ans = json.load(open(DIR + '/answer.json')) if os.path.exists(DIR + '/answer.json') else {}
    for f in ('ad_image_src', 'photo_checked', 'photo_from'):
        if f not in fields:
            fields.append(f)
    fixed = kept = missing = 0
    for r in rows:
        k = rid(r)
        if k not in cands:
            continue
        if k not in ans:
            missing += 1
            continue
        pick = ans[k]
        r['photo_checked'] = '1'
        if pick is not None and pick < len(cands[k]):
            r['ad_image_src'] = r.get('image_url', '')
            r['image_url'] = cands[k][pick]['image']
            r['photo_from'] = 'AliExpress listing of the same product'
            fixed += 1
        else:
            r['photo_from'] = 'ad frame: no clear product photo found'
            kept += 1
    w = csv.DictWriter(open('out/ranked.csv', 'w', newline=''), fieldnames=fields)
    w.writeheader()
    w.writerows(rows)
    print(f'product_photo: {fixed} replaced with a listing photo, {kept} kept the ad frame, {missing} not answered')
    if missing:
        sys.exit(1)


def unchecked(rows):
    return [rid(r) for r in rows if is_ad_frame(r) and r.get('photo_checked') != '1']


if __name__ == '__main__':
    {'find': find, 'apply': apply}[sys.argv[1]]()
