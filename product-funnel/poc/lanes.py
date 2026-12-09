"""Exploration lanes: new categories or product types tried for a fixed period with their own quota.

A lane has its own Gulf Amazon searches, can relax a hard rule for its items, keeps up to `max_per_type`
passes per product type (instead of one), and reserves `quota` of the daily batch so new items are not
crowded out by proven categories. After `end`, look at Ahmed's requests, agreement and ghost results for
the lane, then keep it (move its searches into the normal crawl) or drop it.

Usage:
  python3 lanes.py            # list lanes and whether each is running today
  python3 lanes.py crawl      # Gulf searches for running lanes -> data/raw/lane_<cc>_<id>.json
"""
import datetime as dt
import json
import os
import subprocess
import sys

LANES = [
    {'id': 'beauty_devices', 'name': 'Beauty devices (no liquids)', 'start': '2026-11-25', 'end': '2026-12-01',  # ended early 2 Dec: 7 of 7 grooming devices skipped
     'quota': 10, 'max_per_type': 3, 'min_reviews': 200,  # lane searches are broad: only items with real demand
     # Ghost tests: hair and grooming devices passed 6 of 7 (heated comb, hair removal, nail clipper, callus
     # remover, scalp massager, curler attachment); face-lifting, derma pen and IPL devices failed.
     'queries': ['hair straightener brush', 'heated comb', 'electric nail clipper', 'electric callus remover',
                 'hair removal device women', 'electric scalp massager', 'hair dryer brush', 'facial cleansing brush',
                 'electric nose hair trimmer', 'heated eyelash curler', 'nail drill machine', 'cordless hair curler'],
     # Devices whose titles mention oil, gel, spray or cream go to the judge instead of being rejected as
     # liquids; the judge still rejects real cosmetics with the `cosmetic` code.
     'relax': ['liquid/cosmetic'],
     'device_words': r'\b(device|electric|rechargeable|cordless|usb|trimmer|shaver|epilator|dryer|straightener|curler|'
                     r'curling|comb|massager|brush|machine|led|clipper|callus|remover|drill|warmer|steamer|tool)\b',
     'note': 'Ahmed, 25 Nov: open beauty devices; no liquids or cosmetics.'},
    # Ahmed, 1 Dec: four new trials. Quota 5 each (Ahmed, 2 Dec) so the core batch keeps most of the 50 places.
    # Each relaxes the bulky word list for its own device words (a blood pressure "monitor", a closet "shelf",
    # a car "seat" gap filler, a small "heater"); the judge still rejects anything over 2 kg with `bulky`.
    {'id': 'health_devices', 'name': 'Medical and health devices (no liquids)', 'start': '2026-12-01', 'end': '2026-12-08',  # ended early 9 Dec (Ahmed): 20 of 133 requested, weakest source
     'quota': 5, 'max_per_type': 2, 'min_reviews': 200,
     # Ghost tests: medical devices passed 50% of 22 tests, the best category.
     'queries': ['blood pressure monitor', 'pulse oximeter', 'infrared thermometer', 'neck massager electric',
                 'knee massager heat', 'back pain relief device', 'tens unit muscle stimulator', 'eye massager heated',
                 'foot massager electric', 'posture corrector smart', 'heating pad electric', 'nebulizer portable'],
     'relax': ['bulky/heavy'],
     'device_words': r'\b(monitor|thermometer|oximeter|massager|device|electric|rechargeable|portable|smart|heat|heating|tens)\b',
     'note': 'Ahmed, 1 Dec: medical/health devices lane; no supplements, creams or liquids.'},
    {'id': 'car_accessories', 'name': 'Car accessories', 'start': '2026-12-01', 'end': '2026-12-08',  # ended early 9 Dec (Ahmed): 20 of 133 requested, weakest source
     'quota': 5, 'max_per_type': 2, 'min_reviews': 200,
     # Ghost tests: car items passed 47%. Iraq is a big car market (heat, dust, long drives).
     'queries': ['car seat gap filler', 'tire inflator portable', 'car vacuum cleaner cordless', 'car phone holder magnetic',
                 'car trunk organizer', 'car sun shade windshield', 'car jump starter', 'car seat cushion cooling',
                 'dash cam front and rear', 'car led interior lights', 'car cup holder expander', 'steering wheel lock'],
     'relax': ['bulky/heavy', 'commodity (common in Iraq)'],
     'device_words': r'\b(car|vehicle|auto|automotive|truck|suv|dashboard|windshield|steering|trunk)\b',
     'note': 'Ahmed, 1 Dec: car accessories lane.'},
    {'id': 'power_winter', 'name': 'Power cuts and winter', 'start': '2026-12-01', 'end': '2026-12-08',  # ended early 9 Dec (Ahmed): 20 of 133 requested, weakest source
     'quota': 5, 'max_per_type': 2, 'min_reviews': 200,
     # Iraq: daily power cuts, cold nights December to February.
     'queries': ['rechargeable led lantern', 'emergency light bulb rechargeable', 'rechargeable hand warmer',
                 'heated vest battery', 'electric blanket usb', 'portable power station small', 'solar power bank',
                 'rechargeable desk fan', 'heated insoles rechargeable', 'usb heated gloves', 'mini space heater personal',
                 'motion sensor light rechargeable'],
     'relax': ['bulky/heavy', 'clothing/sized'],
     'device_words': r'\b(rechargeable|battery|usb|heated|heating|heater|warmer|solar|led|electric|power)\b',
     'note': 'Ahmed, 1 Dec: power cut and winter lane (heated wearables are judged as devices).'},
    {'id': 'home_organisation', 'name': 'Home organisation', 'start': '2026-12-01', 'end': '2026-12-08',  # ended early 9 Dec (Ahmed): 20 of 133 requested, weakest source
     'quota': 5, 'max_per_type': 2, 'min_reviews': 200,
     # Strong before/after videos, packs flat and light. Ahmed added an extendable closet shelf on 30 Nov.
     'queries': ['expandable closet shelf', 'under sink organizer expandable', 'spice rack organizer pull out',
                 'drawer divider adjustable', 'shoe rack stackable', 'over door organizer', 'cable management box',
                 'vacuum storage bags', 'hanger space saver', 'fridge organizer bins', 'wall mounted mop holder',
                 'rotating makeup organizer'],
     'relax': ['bulky/heavy', 'clothing/sized'],  # titles say "for clothes, shoes, hats"
     'device_words': r'\b(organizer|organiser|rack|shelf|holder|storage|divider|hanger|bins?|caddy|stackable|expandable)\b',
     'note': 'Ahmed, 1 Dec: home organisation lane.'},
]


def today():
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=3))).date()  # Baghdad


def running(on=None):
    on = on or today()
    return [l for l in LANES if dt.date.fromisoformat(l['start']) <= on <= dt.date.fromisoformat(l['end'])]


def by_id(lane_id):
    return next((l for l in LANES if l['id'] == lane_id), None)


def crawl():
    ls = running()
    if not ls:
        print('no running lane', file=sys.stderr)
        return
    os.makedirs('data/raw', exist_ok=True)
    jobs = [(host, cc, l) for host, cc in (('www.amazon.ae', 'ae'), ('www.amazon.sa', 'sa')) for l in ls]
    for i in range(0, len(jobs), 2):  # at most 2 browsers at once (Amazon throttles bursts)
        procs = []
        for host, cc, l in jobs[i:i + 2]:
            env = {**os.environ, 'HOST': host, 'LANE': l['id']}
            log = open(f"data/raw/lane_{cc}_{l['id']}.log", 'w')
            procs.append(subprocess.Popen(['node', 'scrapers/amazon_search.js', f"data/raw/lane_{cc}_{l['id']}.json",
                                           *l['queries']], env=env, stderr=log))
        for p in procs:
            p.wait()


if __name__ == '__main__':
    if sys.argv[1:] == ['crawl']:
        crawl()
    else:
        on = today()
        for l in LANES:
            state = 'RUNNING' if l in running(on) else ('later' if on < dt.date.fromisoformat(l['start']) else 'ended')
            print(f"{state:8s} {l['name']:32s} {l['start']} → {l['end']}  quota {l['quota']}/day, "
                  f"{l['max_per_type']} per type, {len(l['queries'])} searches")
