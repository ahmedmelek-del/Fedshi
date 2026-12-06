"""Turn Temu search pages fetched through the Apify connector (apify/web-fetch) into crawl rows.

Temu blocks cloud browsers, so the daily run fetches each search page with the Apify connector's web-fetch tool
(formats ["html"], wait 2500). The tool saves a large result as a JSON file; pass those files here.

Usage: python3 -I scrapers/temu_parse.py out.json <query>=<saved result file> [<query>=<file> ...]
Rows have the same shape as the Amazon scrapers: asin "TM<goods id>", title, url, image_url, price "$usd",
reviews = units sold (Temu's "24K+ sold"), rating_count, query, source "temu_top".
"""
import html as htmllib
import json
import re
import sys

# Apify's browser lands on a European Temu store; prices come in that store's currency.
TO_USD = {'L': 1 / 92.0, '€': 1.08, '$': 1.0, '£': 1.27, 'AED': 1 / 3.67, 'SAR': 1 / 3.75}


def sold(s):
    m = re.match(r'([\d.,]+)\s*([KkMm]?)', s)
    if not m:
        return 0
    n = float(m.group(1).replace(',', ''))
    return int(n * {'k': 1e3, 'm': 1e6}.get(m.group(2).lower(), 1))


def parse(page_html, query):
    rows = []
    for part in re.split(r'data-tooltip="goodContainer-', page_html)[1:]:
        gid = re.match(r'(\d+)', part)
        title = re.search(r'data-tooltip-title="([^"]+)"', part)
        if not gid or not title:
            continue
        seg = part[:12000]
        text = re.sub(r'(\s*\|\s*)+', ' | ', re.sub(r'<[^>]+>', ' | ', seg))
        link = re.search(r'href="(/[^"]*-g-\d+\.html)"', seg)
        img = re.search(r'https://img\.kwcdn\.com/[^"\s?]+\.(?:jpg|jpeg|png|webp)', seg)
        s = re.search(r'\|\s*([\d.,]+[KkMm]?\+?)\s*\|\s*sold', text)
        rv = re.search(r'([\d,]+) reviews', text)
        pr = re.search(r'\|\s*(€|\$|£)?\s*([\d.,]+)\s*(L|€|AED|SAR)?\s*\|', text.split('Quick look')[-1])
        usd = ''
        if pr:
            cur = pr.group(1) or pr.group(3) or 'L'
            amount = float(pr.group(2).replace(',', '.')) if cur == '€' else float(pr.group(2).replace(',', ''))
            usd = f"${amount * TO_USD.get(cur, 1):.2f}"
        rows.append({
            'asin': f'TM{gid.group(1)}', 'title': htmllib.unescape(title.group(1)).strip(),
            'url': 'https://www.temu.com' + (link.group(1) if link else f'/g-{gid.group(1)}.html'),
            'image_url': img.group(0) if img else '', 'price': usd,
            'reviews': sold(s.group(1)) if s else 0, 'rating_count': int(rv.group(1).replace(',', '')) if rv else 0,
            'sold': s.group(1) if s else '', 'query': query, 'category': f'Temu search: {query}',
            'source': 'temu_top', 'ad': bool(re.search(r'\|\s*AD\s*\|', text)),
        })
    return rows


def main():
    out, pairs = sys.argv[1], sys.argv[2:]
    rows, seen = [], set()
    for pair in pairs:
        query, path = pair.split('=', 1)
        d = json.load(open(path))
        body = d.get('body', d)
        if isinstance(body, str):
            body = json.loads(body)
        found = parse(body.get('html', ''), query)
        print(f'{query}: {len(found)} products', file=sys.stderr)
        for r in found:
            if r['asin'] not in seen:
                seen.add(r['asin'])
                rows.append(r)
    json.dump(rows, open(out, 'w'), ensure_ascii=False, indent=1)
    print(f'{len(rows)} Temu products -> {out}', file=sys.stderr)


if __name__ == '__main__':
    main()
