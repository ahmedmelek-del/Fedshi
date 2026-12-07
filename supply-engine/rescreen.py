"""Re-screen a partner request through the intl_ rules.

python3 rescreen.py <request.csv> <facts.json> <out_dir> [--db intl_work]

request.csv: line,ref,name_en,name_ar,qty,target_fob_usd (the sheet sent to the partner)
facts.json:  {ref: {price, price_src, l30, rej, inv, pur, all, note}} from Commercial Flow
             price = customer price today (IQD), l30 = orders in the last 30 days,
             rej = rejection rate, inv = stock, all = all-time orders.

The numbers come from the SQL functions in migrations/ (run on a local Postgres that has them),
so the report and the live system can never disagree. Writes <out_dir>/rescreen.csv,
<out_dir>/rescreen.md and <out_dir>/seed.sql (pipeline rows for this batch).
"""
import csv
import json
import subprocess
import sys

req_path, facts_path, out_dir = sys.argv[1:4]
db = sys.argv[sys.argv.index('--db') + 1] if '--db' in sys.argv else 'intl_work'
batch = 'PR-' + req_path.rsplit('pr-', 1)[-1].removesuffix('.csv')

lines = list(csv.DictReader(open(req_path, encoding='utf-8')))
facts = json.load(open(facts_path))


def sql(q):
    r = subprocess.run(['su', 'postgres', '-c', f'psql -X -At -v ON_ERROR_STOP=1 -d {db}'],
                       input=q, capture_output=True, text=True)
    if r.returncode:
        sys.exit(r.stderr)
    return r.stdout.strip()


def lit(v):
    return 'null' if v is None else repr(float(v))


rows = []
for ln in lines:
    f = facts.get(ln['ref'], {})
    price = f.get('price')
    l30, rej = f.get('l30'), f.get('rej') or 0
    daily = l30 * (1 - rej) / 30 if l30 else None          # net daily sales, own history
    q = f"""select jsonb_build_object(
      'speed',      intl_daily_speed({lit(daily)}, null),
      'max_fob',    intl_target_fob({lit(price)}, null, 'sea'),
      'sea_landed', intl_landed_iqd({ln['target_fob_usd']}, null, 'sea'),
      'test_price', intl_test_price(intl_landed_iqd({ln['target_fob_usd']}, null, 'sea')))"""
    r = json.loads(sql(q))
    speed, max_fob = r['speed'], r['max_fob']
    sheet_fob, qty = float(ln['target_fob_usd']), int(ln['qty'])
    fob = min(sheet_fob, max_fob) if max_fob and max_fob > 0 else sheet_fob
    size = {}
    for mode in ('sea', 'air'):
        size[mode] = json.loads(sql(f"select intl_size('{mode}', {lit(speed)}, {fob})")) if speed else None
    now = json.loads(sql(f"select intl_size('sea', {lit(speed)}, {sheet_fob}, {qty})")) if speed else None

    evidence = 'own_history' if daily and daily >= 0.5 else ('none' if not f else 'stale_history')
    blocking = lambda z: z['line_usd'] >= 3000 and 'past_day_180' not in z['flags']
    mode = ''
    if not f:
        decision, why = 'retest', 'no Fedshi sales history: staged test first'
    elif price is None:
        decision, why = 'price_check', f.get('note') or 'no customer price on file'
    elif max_fob is not None and max_fob <= 0.5:
        decision, why = 'drop', f'no FOB works at {price:,.0f} IQD'
    elif evidence != 'own_history':
        decision = 'confirm_speed'
        why = (f"{daily:.1f} net/day in the last 30 days" if daily else "no sales in the last 30 days") + \
              f" (stock {f.get('inv')}, {f.get('all') or '?'} orders all-time)"
    elif blocking(size['sea']) or blocking(size['air']):
        decision = 'keep_lower_fob' if sheet_fob > max_fob else 'keep'
        mode = 'sea' if blocking(size['sea']) and size['sea']['qty'] >= size['air']['qty'] * 0.5 else \
               ('split' if blocking(size['sea']) else 'air')
        why = {'sea': 'sea line clears $3K', 'split': 'split: air batch to start, bulk by sea',
               'air': 'air: sea line under $3K in the 45-day window'}[mode]
    else:
        decision, why = 'local_or_small_air', f"line under $3K at {speed:.1f}/day (2x history)"
    rows.append({
        'line': ln['line'], 'ref': ln['ref'], 'name': ln['name_en'], 'decision': decision, 'why': why,
        'evidence': evidence, 'mode': mode, 'price_iqd': price, 'net_daily': round(daily, 1) if daily else None,
        'sheet_qty': qty, 'sheet_fob': sheet_fob, 'sheet_line_usd': round(qty * sheet_fob),
        'max_fob_sea': max_fob, 'send_fob': round(fob, 2),
        'sheet_qty_sold_out_day': now and now['sold_out_day'], 'sheet_qty_flags': ' '.join(now['flags']) if now else '',
        'sea_qty': size['sea'] and size['sea']['qty'], 'sea_line_usd': size['sea'] and size['sea']['line_usd'],
        'air_qty': size['air'] and size['air']['qty'], 'air_line_usd': size['air'] and size['air']['line_usd'],
    })

with open(f'{out_dir}/rescreen.csv', 'w', newline='', encoding='utf-8') as fh:
    w = csv.DictWriter(fh, fieldnames=list(rows[0]))
    w.writeheader()
    w.writerows(rows)

# Summary
order = ['keep', 'keep_lower_fob', 'confirm_speed', 'price_check', 'retest', 'local_or_small_air', 'drop']
label = {'keep': 'Keep as is', 'keep_lower_fob': 'Keep at lower FOB', 'confirm_speed': 'Confirm speed (out of stock, no recent sales)',
         'price_check': 'Price check', 'retest': 'Re-test before PR (no Fedshi history)',
         'local_or_small_air': 'Keep local / small air (line under $3K)', 'drop': 'Drop (fails price gate)'}
md = [f'# Re-screen of {batch} ({len(rows)} lines, ${sum(r["sheet_line_usd"] for r in rows):,.0f} at sheet FOB)', '',
      '| Decision | Lines | Sheet value (USD) |', '| --- | --- | --- |']
for d in order:
    g = [r for r in rows if r['decision'] == d]
    if g:
        md.append(f'| {label[d]} | {len(g)} | {sum(r["sheet_line_usd"] for r in g):,.0f} |')
md += ['', '| # | Ref | Item | Decision | Mode | Why | Price | Net/day | Sheet FOB | Max FOB (sea) | Sheet qty sold out (day) | Sea qty / $ | Air qty / $ |',
       '| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |']
for r in rows:
    fmt = lambda q, v: f'{q:,} / {v:,.0f}' if q else ''
    price = f"{r['price_iqd']:,.0f}" if r['price_iqd'] else ''
    md.append(f"| {r['line']} | {r['ref']} | {r['name']} | {label[r['decision']]} | {r['mode']} | {r['why']} | "
              f"{price} | {r['net_daily'] or ''} | {r['sheet_fob']:.2f} | "
              f"{r['max_fob_sea'] if r['max_fob_sea'] is not None else ''} | {r['sheet_qty_sold_out_day'] or ''} {r['sheet_qty_flags']} | "
              f"{fmt(r['sea_qty'], r['sea_line_usd'] or 0)} | {fmt(r['air_qty'], r['air_line_usd'] or 0)} |")
open(f'{out_dir}/rescreen.md', 'w', encoding='utf-8').write('\n'.join(md) + '\n')

# Pipeline rows: everything is on the partner request; the decision rides in flags until it is confirmed.
esc = lambda s: "'" + str(s).replace("'", "''") + "'" if s not in (None, '') else 'null'
src = {r['ref']: r for r in lines}
vals = []
for r in rows:
    ev = {'own_history': "'own_history'", 'none': "'none'"}.get(r['evidence'], 'null')
    vals.append(f"({esc(r['ref'])}, {esc(r['name'])}, {esc(src[r['ref']]['name_ar'])}, 'legacy_list', 'quote_requested', {ev}, "
                f"{lit(r['price_iqd'])}, {lit(r['net_daily'])}, {r['send_fob']}, {r['sheet_qty']}, {esc(batch)}, "
                f"array[{esc('rescreen:' + r['decision'])}], {esc(r['why'])})")
open(f'{out_dir}/seed.sql', 'w', encoding='utf-8').write(
    "set local intl.by = 'rescreen.py';\nset local intl.reason = 'loaded from the partner request sheet';\n"
    'insert into public.intl_pipeline (ref, name_en, name_ar, funnel, stage, evidence, customer_price_iqd, net_daily_sales,'
    ' target_fob_usd, qty, batch, flags, notes) values\n' + ',\n'.join(vals) +
    '\non conflict (ref) do update set target_fob_usd = excluded.target_fob_usd, flags = excluded.flags, notes = excluded.notes;\n')
print('\n'.join(md[:12]))
