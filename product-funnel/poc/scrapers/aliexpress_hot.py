"""AliExpress hot products that ship to Iraq (Ahmed, 17 Dec), from the free AliExpress Affiliate API
(method aliexpress.affiliate.hotproduct.query, ship_to_country IQ, sorted by last-30-day sales).
Clean listing photos and real prices, so these cards don't suffer from the AliExpress rate limit on page reads.

The API signs every call with the app secret, so the proxy can't add the key for us. Ahmed saves his AliExpress
Portals app key, app secret and tracking id on the review page (private area data/users/<id>/aliexpress, fields
app_key, app_secret, tracking_id); the run copies that doc to /root/.fedshi/aliexpress.txt exactly like the funnel
key (DAILY_RUN.md step 0) and deletes /root/.fedshi at the end. This script reads it, never prints it, and does
nothing when it is missing.

Usage (from product-funnel/poc): python3 -I scrapers/aliexpress_hot.py data/raw/ali_hot.json
"""
import datetime as dt
import hashlib
import hmac
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

KEY_TXT = os.path.expanduser('~/.fedshi/aliexpress.txt')
API = 'https://api-sg.aliexpress.com/sync'
METHOD = 'aliexpress.affiliate.hotproduct.query'
# AliExpress first-level categories that suit Iraq COD (no clothing, beauty, pets, food); 4 a day, rotated.
CATEGORIES = {
    '13': 'Home improvement', '15': 'Home & garden', '44': 'Consumer electronics', '34': 'Automobiles & motorcycles',
    '39': 'Lights & lighting', '1420': 'Tools', '6': 'Home appliances', '509': 'Phones & telecommunications',
    '7': 'Computer & office', '18': 'Sports & entertainment',
}
PER_CAT = 50
MIN_SOLD = 300  # 30-day orders


def load_key():
    try:
        raw = open(KEY_TXT).read()
    except FileNotFoundError:
        return None
    out = {}
    for f in ('app_key', 'app_secret', 'tracking_id'):
        m = re.search(rf'"{f}"\s*:\s*"([^"]+)"', raw)
        if m:
            out[f] = m.group(1)
    return out if out.get('app_key') and out.get('app_secret') else None


def call(key, params):
    p = {'app_key': key['app_key'], 'method': METHOD, 'sign_method': 'sha256',
         'timestamp': str(int(time.time() * 1000)), **params}
    base = ''.join(f'{k}{p[k]}' for k in sorted(p))
    p['sign'] = hmac.new(key['app_secret'].encode(), base.encode(), hashlib.sha256).hexdigest().upper()
    req = urllib.request.Request(API, data=urllib.parse.urlencode(p).encode(), method='POST',
                                 headers={'Content-Type': 'application/x-www-form-urlencoded;charset=utf-8'})
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.load(r)


def main(out):
    key = load_key()
    if not key:
        json.dump([], open(out, 'w'))
        print('AliExpress hot products: no key saved on the review page yet (skipped)', file=sys.stderr)
        return
    day = dt.date.today().toordinal()
    ids = list(CATEGORIES)
    cats = [ids[(day * 4 + k) % len(ids)] for k in range(4)]
    rows, errors = {}, []
    for c in cats:
        try:
            d = call(key, {'category_ids': c, 'ship_to_country': 'IQ', 'target_currency': 'USD',
                           'target_language': 'EN', 'sort': 'LAST_VOLUME_DESC', 'page_size': str(PER_CAT),
                           'page_no': '1', **({'tracking_id': key['tracking_id']} if key.get('tracking_id') else {})})
        except Exception as e:
            errors.append(f'{CATEGORIES[c]}: {str(e)[:100]}')
            continue
        res = (d.get('aliexpress_affiliate_hotproduct_query_response') or {}).get('resp_result') or {}
        if str(res.get('resp_code')) not in ('200', '') and not res.get('result'):
            errors.append(f"{CATEGORIES[c]}: {res.get('resp_msg') or d.get('error_response', {}).get('msg', '')}"[:120])
            continue
        prods = (((res.get('result') or {}).get('products') or {}).get('product')) or []
        for p in prods:
            sold = int(p.get('lastest_volume') or 0)
            if sold < MIN_SOLD or not p.get('product_title'):
                continue
            pid = str(p.get('product_id'))
            price = p.get('target_sale_price') or p.get('target_app_sale_price') or ''
            rows[pid] = {
                'asin': f'AE{pid}', 'title': p['product_title'], 'url': p.get('product_detail_url') or '',
                'image_url': p.get('product_main_image_url') or '', 'price': f'${price}' if price else '',
                'factory_usd': float(price) if re.fullmatch(r'[\d.]+', str(price)) else None,
                'reviews': sold, 'rating': p.get('evaluate_rate'),
                'category': ' > '.join(x for x in (p.get('first_level_category_name'),
                                                   p.get('second_level_category_name')) if x),
                'signal': f"AliExpress hot product, ships to Iraq: {sold:,} orders in 30 days"
                          + (f", {p['evaluate_rate']} positive" if p.get('evaluate_rate') else ''),
                'ali_url': p.get('product_detail_url') or '', 'source': 'ali_hot',
            }
    json.dump(list(rows.values()), open(out, 'w'), indent=1, ensure_ascii=False)
    print(f"AliExpress hot products: {len(rows)} with {MIN_SOLD}+ orders in "
          f"{', '.join(CATEGORIES[c] for c in cats)}" + (f"; errors: {'; '.join(errors)}" if errors else ''),
          file=sys.stderr)


if __name__ == '__main__':
    main(sys.argv[1])
