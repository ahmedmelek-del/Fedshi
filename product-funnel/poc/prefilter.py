"""Rule-based hard filters for raw candidates (step 1 of scoring).

Drops: excluded categories (clothing/sized, liquids/cosmetics, fragile), big brands,
out-of-window seasonal items (see seasons.py), out-of-range prices, and items too heavy/bulky for air (by keyword).
Usage: python3 prefilter.py data/amazon_new_releases.json data/candidates.json [data/seen_asins.txt]
The optional seen file lists ASINs already shown on the review page; they are skipped.
"""
import json
import re
import sys

import lanes
import seasons

EXCLUDE = {
    'clothing/sized': r"\b(rings|ring size|necklace|bracelet|earrings?|shirt|t-shirt|dress|hoodie|sweater|jacket|pants|leggings|socks?|shoes?|sneakers?|boots?|slippers?|pajamas?|bra|underwear|costume|hat|beanie|gloves?|onesie|romper|swimsuit|size \d)\b",
    'liquid/cosmetic': r"(\b\d+(\.\d+)? ?(ml|l|ltr|litres?|liters?|oz)\b)|\b(softener|floor cleaner|disinfectant|refill cartridge|eye patch|cleanser|balm|wipes|dryer sheets|detergent|toner|moisturi[sz]er|lotion|serum|cream|shampoo|conditioner|oil|perfume|cologne|spray|gel|liquid|soap|wash|cleaner solution|ink|paint|polish|makeup|lipstick|mascara|sunscreen|supplement|vitamin|gummies|capsules?|tea|coffee beans|sauce|snack|food|face mask|sheet mask|facial mask|peel off|eye patches|spot patches|retinal|retinol|collagen|niacinamide|deodorant|anti-perspirant|lip liner|lip stain|hair colou?r|dishwasher tabs|dishwasher tablets|protein powder|whey|creatine|magnesium|electrolytes?|probiotic|tissues?|toilet paper|toilet roll|copy paper|moisture absorber|calcium chloride|probiotics?|prebiotics?|enzymes?|herbal blend|detox|drink mix|vodka|whisk(e)?y|beer|wine|liquor|alcohol|candles?|air freshener|car freshener|de-?icer|fragrance)\b",
    'fragile': r"\b(glass|ceramic|porcelain|crystal|mirror|marble|stoneware)\b",
    'bulky/heavy': r"\b(ladder|stepladder|step stool|vibration plate|yoga mat|mop|bucket|heater|grill|smoker|chair|table|desk|sofa|mattress|cabinet|shelf|shelving|bike|bicycle|scooter|treadmill|tent|stroller|car seat|crib|playpen|tv\b|monitor|printer|refrigerator|freezer|air fryer|oven|microwave|vacuum cleaner|generator|tire|tyre|lawn mower|kayak)\b",
    'pets (not a market in Iraq)': r"\b(dogs?|cats?|puppy|puppies|kitten|pet|pets|paw|leash|litter|aquarium|bird seed|chicken dewormer)\b",
    'commodity (common in Iraq)': r"\b(screen protector|phone case|case for iphone|for iphone \d+ pro|for galaxy s\d+|hdmi cable|usb.?c cable|charging cable|hdmi|charger block|wall charger|earbuds|earphones|headphones|memory card|micro ?sd|power strip|resistance bands|smart band|instax|film)\b",
    'not-physical/regulated': r"\b(gift card|subscription|kindle|ebook|book|dvd|blu-ray|knife|knives|blade|gun|airsoft|tactical|vape|lighter|drone|playstation 5|ps5|xbox|nintendo switch|trading cards?|mega box|factory sealed|golf balls?|pro v1|calendar|notebook|colou?ring books?|jigsaw|puzzle evening|gift voucher|replacement band|replacement strap|compatible with (whoop|apple watch|fitbit|garmin))\b",
    # US-sourced items (FreeSpyAds is US Facebook ads) that don't sell, or can't be sold, in Iraq.
    'not for Iraq: snow/ice or US climate': r"\b(snow ?(shovel|blower|thrower|plow|brush|chains?|removal|melt|brick)|ice (scraper|melt)|snow scraper|windshield (snow|ice) cover|de-?icing|snowmobile|sled|ski (carrier|rack|boots?|goggles|poles)|snowboard|winteriz\w*|camper van|tire chains|lawn (sweeper|aerator|edger|dethatcher)|mailbox|storm door)\b",
    'not for Iraq: US culture/sports/politics': r"\b(american flag|us flag|usa flag|flag of the united states|veterans?|vietnam veteran|us army|us navy|usmc|nfl|nba|mlb|nhl|ncaa|super ?bowl|baseball|american football|hockey|dallas cowboys|maga|trump|biden|democrat|republican|john deere|harley|nascar|route 66|thanksgiving|memorial day|labor day|juneteenth|cinco de mayo|mardi gras|groundhog|deer|whitetail|duck call|turkey call|tree stand|hunting blind|bow hunting|license plate frame)\b",
    'not for Iraq: religious (non-Islamic) or occult': r"\b(bible|jesus|christian|scripture|psalms?|rosary|crucifix|nativity|church|faith|holy family|god bless|(wooden|holy|metal|wall) cross|cross (decor|lamp|necklace|pendant|ornament|wall art|grave)|cross my heart|cemetery|grave|in loving memory|tarot|ouija|witch\w*|occult|pentagram|spells?|zodiac|astrology|crystal healing|buddha|hindu|ganesh)\b",
    'not for Iraq: alcohol, pork, gambling, adult': r"\b(bacon|pork|cocktails?|bartender|bar tools?|whisk(e)?y stones?|decanter|wine|beer|keg|hip flask|shot glass(es)?|liquor|poker|casino|slot machine|roulette|lottery|betting|adult toys?|sex|sexy|erotic|lingerie|vibrator|dildo|bdsm|condoms?|pride flag|lgbt\w*|israel\w*)\b",
    'not for Iraq: weapon or regulated': r"\b(pepper spray|stun gun|taser|crossbow|brass knuckles?|knuckle duster|nunchucks?|baton|ammo|ammunition|holster|rifle|pistol|bullet ?proof|body armou?r|(green|high[- ]power|burning) laser|ir laser pointer|infrared laser device|laser pointer pen|lock ?pick|fireworks?|ham radio|radar detector|police scanner|spy camera|hidden camera(?! detector))\b",
    'not for Iraq: fake saving claims (returns)': r"\b(energy saver|power saver|electricity sav(ing|er)|fuel saver|gas saver|emf (protection|blocker)|electromagnetic (antifreeze|snow))\b",
}
BRANDS = r"^(yeti|stanley|owala|cuisinart|kitchenaid|ember|apple|samsung|sony|bose|jbl|anker|lego|hasbro|mattel|barbie|nike|adidas|dyson|ninja|shark|instant pot|ring|blink|amazon|echo|fire tv|google|logitech|disney|marvel|pokemon|hot wheels|fisher-price|vtech|melissa|crayola|hydro ?flask|ninja|black\+decker|dewalt|milwaukee|ryobi|craftsman|makita|bosch|garmin|fitbit|meta|nintendo|playstation|xbox|weber|traeger|coleman|igloo|rubbermaid|oxo|lodge|le creuset|pyrex|corelle|zojirushi|keurig|nespresso|breville|hamilton beach|kong|chewy|purina|pampers|huggies|graco|chicco|ergobaby|dr\. brown|philips|braun|oral-b|gillette|energizer|duracell|xiaomi|redmi|ugreen|soundcore|cerave|la roche|levoit|sandisk|fujifilm|waterwipes|bounce|torras|baseus|huawei|honor|oppo|realme|lenovo|hp|dell|asus|acer|tp-link|kingston|lexar|nivea|vaseline|johnson|dettol|tefal|moulinex|kenwood|black \+ decker|panasonic|sharp|toshiba|lg|tecno|infinix|joyroom|belkin|spigen|otterbox|esr|mi|casio|speedo|rubik'?s|jenga|command|titleist|taylormade|whoop|govee|kleenex|fairy|persil|maybelline|l[’']?or[ée]al|the ordinary|intex|fiskars|honeywell|wilson|hyperx|maped|pentel|oxford|utopia|play-doh|medicube|biodance|celimax|abib|uriage|optimum nutrition|thorne|now foods|tramontina|vileda|alfanar|hala|skillmatics|picassotiles|bright starts|wahl|remington|revlon|beurer|amope|dr\.? scholl'?s|wet n wild|babyliss|conair|panasonic|braun|tymo|dreame|laifen|sharkninja|foreo|nuface|omron|microlife|withings|rossmax|sanitas|medisana|homedics|theragun|renpho)\b"
KIDS_TOY = r"\b(toys for|magnetic tiles|building blocks|stem|toy|toys|kids|children|toddler|plush|squishy|doll|puzzle|blind box|play-?doh|nerf|pretend play|ages? \d)"
# US Facebook ads (FreeSpyAds `fb_ads_us`), Ahmed 17 Dec: 1,174 a day and mostly skipped as US-habit tools.
# Requests went to show-effect gadgets (projectors, lights) and home/family problem solvers; skips to tools, DIY,
# hobby, decor and fitness. So: drop those categories unless the item is a show-effect gadget, and keep only ads
# that are new (first ad in 3 weeks), growing fast (100+ new ads in 7 days) or very widely run (40+ stores).
# Watched-store tests and new one-product stores are not affected.
US_ADS_WEAK = {'Tools & Repair', 'Crafts & DIY', 'Outdoor, Garden & Camping', 'Home Decor & Furniture',
               'Sports & Fitness', 'Baby & Toys'}
SHOW_EFFECT = r"\b(projector|projection|hologra\w*|led|light|lights|glow\w*|levitat\w*|neon|laser|lamp)\b"


def us_ads_reason(r, t):
    if (r.get('sources') or [r.get('source')]) != ['fb_ads_us']:
        return None  # also on another source (a cross-market signal): keep
    cat = (r.get('category') or '').split(': ', 1)[-1]
    if cat in US_ADS_WEAK and not re.search(SHOW_EFFECT, t):
        return 'US ads: weak category for Iraq (tools, DIY, hobby, decor, fitness)'
    if not (r.get('early') or (r.get('new7d') or 0) >= 100 or (r.get('stores') or 0) >= 40):
        return 'US ads: weak signal (not new, not growing, under 40 stores)'
    return None


TRENDY_REVIEWS = 1000  # kids' toys only pass when clearly trending (Ahmed: toys rarely make good orders)

STOP = set("for with and the of in to a an on by from new 2026 2027 upgraded pack pcs set 1 2 3 4 5 6 portable mini rechargeable".split())


def tokens(t):
    t = re.split(r"[|,(]", t.lower())[0]
    return {w for w in re.findall(r"[a-z]+", t) if w not in STOP and len(w) > 2}


def similar(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def price(p):
    m = re.search(r"[\d.]+", (p or '').replace(',', ''))
    return float(m.group()) if m else None


def main(src, dst, seen_path=None):
    rows = json.load(open(src))
    seen = set()
    if seen_path:
        try:
            seen = {l.strip() for l in open(seen_path) if l.strip()}
        except FileNotFoundError:
            pass
    # Titles of everything already shown on the review page: skip the same kind of product.
    shown = []
    try:
        shown = [tokens(l) for l in open('data/seen_titles.txt') if l.strip()]
    except FileNotFoundError:
        pass
    kept, dropped, rejected = [], {}, []
    seen_titles = set()
    for r in rows:
        t = r['title'].lower()
        if r.get('asin') in seen:
            dropped['already reviewed'] = dropped.get('already reviewed', 0) + 1
            continue
        reason = next((k for k, rx in EXCLUDE.items() if re.search(rx, t)), None)
        lane = lanes.by_id(r.get('lane')) if r.get('lane') else None
        if (reason and lane and reason in lane.get('relax', []) and re.search(lane['device_words'], t)
                and not re.search(r"\b\d+(\.\d+)? ?(ml|l|ltr|litres?|liters?|oz|fl)\b", t)):
            reason = None  # looks like a device: the judge decides (it rejects real cosmetics with `cosmetic`)
        if not reason and lane and len(r.get('sources') or []) <= 1 and (r.get('reviews') or 0) < lane.get('min_reviews', 0):
            reason = 'lane item with little demand'
        if not reason:
            reason = us_ads_reason(r, t)
        ev, state = seasons.classify(t)
        if not reason and state == 'never':
            reason = 'western holiday (no market in Iraq)'
        elif not reason and state in ('too late', 'too early'):
            reason = f'season {state}'
        elif state == 'open':
            r = {**r, 'season': ev['id']}
        if not reason and re.search(KIDS_TOY, t) and r.get('reviews', 0) < TRENDY_REVIEWS:
            reason = 'kids toy (not trending)'
        if not reason and shown:
            tk = tokens(r['title'])
            if any(similar(tk, s2) >= 0.5 for s2 in shown):
                reason = 'same type as an item already shown'
        if not reason and re.search(BRANDS, t):
            reason = 'big brand'
        usd = price(r.get('price'))
        key = t[:40]
        if not reason and key in seen_titles:
            reason = 'duplicate'
        if reason:
            dropped[reason] = dropped.get(reason, 0) + 1
            rejected.append({**r, 'usd': usd, 'reason': reason})
            continue
        seen_titles.add(key)
        kept.append({**r, 'usd': usd})
    # Strongest upstream signal first: on several stores/lists, then Gulf, then most reviews.
    kept.sort(key=lambda r: (-len(r.get('sources') or [1]), -int(bool(r.get('gulf'))), -(r.get('reviews') or 0)))
    n_season = sum(1 for r in kept if r.get('season'))
    if n_season:
        print(f'{n_season} in-season items (open: ' + ', '.join(e['name'] for e in seasons.open_events()) + ')')
    json.dump(kept, open(dst, 'w'), indent=1, ensure_ascii=False)
    # Every rejection is kept with its reason, so each crawled item ends up with a recorded decision.
    json.dump(rejected, open('data/rule_rejects.json', 'w'), ensure_ascii=False)
    print(f"in {len(rows)} -> kept {len(kept)}")
    for k, v in sorted(dropped.items(), key=lambda x: -x[1]):
        print(f"  dropped {v:4d}  {k}")


if __name__ == '__main__':
    main(*sys.argv[1:4])
