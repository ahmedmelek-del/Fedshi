-- International Supply Engine — phase 2: lanes, agent intake, China offers, testing flow, PR list.
--
--   lane scout agent ──> intl_intake (one lane = category x shipping type)
--   china sourcer    ──> intl_offers (1688 / Alibaba / Made-in-China / partner), priced through the gate
--   best offer that clears the gate ──> intl_pipeline 'awaiting_test_approval'   (human gate 1)
--   approved ──> intl_tests (lane criteria) ──> daily verdicts from Meta spend + Fedshi orders
--   passed ──> intl_pr_ready (sized, flagged) ──> intl_raise_pr ──> 'quote_requested' (the partner request)
--
-- New objects only. Agents call the intl_agent_* functions with the x-sourcing-token header (same as the scout).

insert into public.intl_settings (key, value, note) values
  ('cny_per_usd',            6.65, 'CNY per USD (30 Nov 2026, XE 6.654); the sourcer refreshes it weekly'),
  ('cn_fob_uplift',         -0.02, 'Partner FOB vs 1688 price for the gate: the partner buys 2-10% below 1688 (Ahmed); the gate uses the safe end'),
  ('cn_fob_target_discount', 0.10, 'FOB we ask the partner for: 1688 price less this (the good end of 2-10%)'),
  ('max_kg_air',             1.9,  'Intake: max billed kg a unit for air lanes (normal, medical)'),
  ('max_kg_air_battery',     0.8,  'Intake: max billed kg a unit for air battery lanes'),
  ('max_cbm_unit',           0.09, 'Intake: max CBM a unit for sea lanes'),
  ('max_cbm_unit_bulky',     0.25, 'Intake: max CBM a unit for bulky sea lanes (furniture, large appliances, ...)'),
  ('ahead_bonus',            15,   'Sourcing priority: points added to a not-yet-in-Iraq find (half for early in Iraq)'),
  ('offers_per_intake',      5,    'China offers the sourcer keeps per intake row'),
  ('min_offer_match',        0.6,  'Offer must match the intake product at least this well (0-1) to be priced'),
  ('test_delivery_iqd',      0,    'ASSUMPTION: delivery the seller pays per order (0 = customer pays delivery); comes off the reseller profit for T'),
  ('max_test_reject_ratio',  1.25, 'After a pass: test-order rejection may be at most this x the lane''s rejection'),
  ('min_resolved_orders',    8,    'Rejection check runs once this many test orders are delivered or rejected'),
  ('auto_apply_verdicts',    0,    '0 = verdicts are suggested and a person confirms; 1 = pass/stop applied automatically')
on conflict (key) do nothing;

-- ---------------------------------------------------------------------------
-- Lanes: category x shipping type.
--   core      = a Fedshi category; delivery_rate = 1 - its 30-day rejection rate (assortment export, 7 Dec 2026)
--   expansion = a category Fedshi does not sell yet (delivery rate: the global 0.70 until it has history)
--   open      = anything new that fits no lane, mostly from the trend radar
-- Bulky lanes (high-value, large items) are sea only, up to 0.25 CBM a unit.
-- ---------------------------------------------------------------------------
with l(kind, cat_ar, cat_en, slug, dr, modes, bulky, kw_en, kw_cn) as (values
  ('core', 'منوعات',                 'Miscellaneous',          'misc',               0.76, array['air', 'sea'],         false, array['gadget', 'home organizer', 'viral product'],         array['家居神器', '收纳', '创意小商品']),
  ('core', 'اجهزة المنزل',           'Home appliances',        'home_appliances',    0.71, array['air', 'sea'],         false, array['steam cleaner', 'heater', 'vacuum'],                 array['小家电', '挂烫机', '取暖器']),
  ('core', 'أجهزة طبية',             'Medical devices',        'medical',            0.63, array['air_medical', 'sea'], false, array['massager', 'posture corrector', 'blood pressure'],   array['按摩器', '护腰', '血压计']),
  ('core', 'أثاث منزلي',             'Home furniture',         'furniture',          0.74, array['sea'],                true,  array['shoe rack', 'folding table', 'storage cabinet'],     array['鞋架', '折叠桌', '收纳柜']),
  ('core', 'الكترونيات و اكسسوارات', 'Electronics',            'electronics',        0.70, array['air_battery', 'sea'], false, array['wireless earbuds', 'smart watch', 'projector'],      array['蓝牙耳机', '智能手表', '投影仪']),
  ('core', 'أجهزة العناية الشخصية',  'Personal care devices',  'personal_care',      0.72, array['air_battery', 'sea'], false, array['hair dryer brush', 'shaver', 'epilator'],            array['吹风梳', '剃须刀', '脱毛器']),
  ('core', 'أجهزة رياضية',           'Sports equipment',       'sports',             0.76, array['air', 'sea'],         false, array['resistance bands', 'ab roller', 'massage gun'],      array['拉力带', '健腹轮', '筋膜枪']),
  ('core', 'عدد وادوات',             'Tools',                  'tools',              0.78, array['air', 'sea'],         false, array['cordless drill', 'tool set', 'laser level'],         array['电钻', '工具套装', '水平仪']),
  ('core', 'مستلزمات السيارة',       'Car accessories',        'car',                0.61, array['air', 'sea'],         false, array['car vacuum', 'phone holder', 'seat cushion'],        array['车载吸尘器', '车载支架', '汽车坐垫']),
  ('core', 'ادوات المطبخ',           'Kitchen tools',          'kitchen_tools',      0.76, array['air', 'sea'],         false, array['vegetable chopper', 'knife set', 'oil sprayer'],     array['切菜器', '刀具套装', '油壶']),
  ('core', 'اجهزة المطبخ',           'Kitchen appliances',     'kitchen_appliances', 0.78, array['sea'],                false, array['air fryer', 'blender', 'electric kettle'],           array['空气炸锅', '破壁机', '电水壶']),
  ('expansion', 'طاقة شمسية وبدائل الكهرباء', 'Solar & power backup',  'solar',         null, array['air_battery', 'sea'], true,  array['solar light', 'portable power station', 'solar fan'], array['太阳能灯', '户外电源', '太阳能风扇']),
  ('expansion', 'تبريد',                      'Cooling',               'cooling',       null, array['air_battery', 'sea'], true,  array['air cooler', 'neck fan', 'misting fan'],              array['冷风机', '挂脖风扇', '喷雾风扇']),
  ('expansion', 'إنارة وإضاءة',               'Lighting',              'lighting',      null, array['air', 'sea'],         false, array['led strip', 'motion sensor light', 'chandelier'],     array['灯带', '感应灯', '吊灯']),
  ('expansion', 'مستلزمات الحيوانات',         'Pet supplies',          'pets',          null, array['air', 'sea'],         false, array['cat litter box', 'pet feeder', 'bird cage'],          array['猫砂盆', '自动喂食器', '鸟笼']),
  ('expansion', 'مستلزمات الأم والطفل',       'Baby & mother',         'baby',          null, array['air', 'sea'],         false, array['baby carrier', 'bottle warmer', 'stroller'],          array['婴儿背带', '暖奶器', '婴儿推车']),
  ('expansion', 'رحلات وحدائق',               'Outdoor, camping & garden', 'outdoor',   null, array['air', 'sea'],         true,  array['camping tent', 'garden hose', 'bbq grill'],           array['帐篷', '花园水管', '烧烤架']),
  ('expansion', 'المنزل الذكي والكاميرات',    'Smart home & security', 'smart_home',    null, array['air_battery', 'sea'], false, array['wifi camera', 'smart lock', 'video doorbell'],        array['监控摄像头', '智能门锁', '可视门铃']),
  ('expansion', 'تحسين المنزل والحمام',       'Home improvement & bath', 'home_improvement', null, array['air', 'sea'],    false, array['shower head', 'faucet', 'wall shelf'],                array['花洒', '水龙头', '置物架']),
  ('expansion', 'أجهزة كبيرة',                'Large appliances',      'big_appliances', null, array['sea'],               true,  array['water dispenser', 'mini washing machine', 'electric oven'], array['饮水机', '迷你洗衣机', '电烤箱']),
  ('expansion', 'معدات رياضية كبيرة',         'Large fitness equipment', 'fitness_big', null, array['sea'],                true,  array['treadmill', 'exercise bike', 'weight bench'],         array['跑步机', '动感单车', '哑铃凳']),
  ('open', 'جديد (خارج الفئات)',              'Open: new categories',  'open',          null, array['air', 'sea'],         false, array[]::text[],                                             array[]::text[])
), x as (
  select l.*, m from l, unnest(l.modes) m
)
insert into public.intl_lanes (id, kind, category_ar, category_en, mode, freight_class, agent, weekly_quota, criteria, intake_rules, seeds, note)
select slug || ':' || m, kind, cat_ar, cat_en,
       case when m like 'air%' then 'air' else 'sea' end,
       case m when 'air_battery' then 'battery' when 'air_medical' then 'medical' else 'normal' end,
       case kind when 'open' then 'trend-radar' else 'scout-' || slug || '-' || m end,
       case when slug in ('misc', 'open') then 20 when kind = 'expansion' then 5 else 10 end,
       case when dr is not null then jsonb_build_object('delivery_rate', dr) else '{}'::jsonb end,
       case
         when m = 'sea' and bulky then jsonb_build_object('max_cbm_unit', intl_s('max_cbm_unit_bulky'), 'bulky', true)
         when m = 'sea' then jsonb_build_object('max_cbm_unit', intl_s('max_cbm_unit'))
         when m = 'air_battery' then jsonb_build_object('max_kg', intl_s('max_kg_air_battery'),
                                       'exclude', array['liquid', 'spray', 'aerosol', 'powder'],
                                       'note', 'built-in lithium only, under 100 Wh; bigger batteries go by sea')
         else jsonb_build_object('max_kg', intl_s('max_kg_air'),
                                 'exclude', array['liquid', 'spray', 'aerosol', 'powder', 'magnet', 'battery'])
       end,
       jsonb_build_object('keywords_en', kw_en, 'keywords_cn', kw_cn,
                          'sources', case kind when 'open'
                            then array['douyin', '1688_hot', 'tiktok_shop', 'amazon_movers', 'gulf_ads', 'aliexpress']
                            else array['meta_ad_library', 'gulf_ads', 'tiktok', 'competitor_store', 'amazon', '1688_hot'] end),
       case when m = 'sea' and bulky then 'Sea, bulky: high-value large items; 7-day test'
            when m = 'sea' then 'Sea: 7-day test, needs steady demand for the whole selling window'
            else 'Air: 3-day test, small first batch, re-order by sea once it sells' end
from x
on conflict (id) do nothing;

-- Effective criteria per lane (lane override, else the global setting), for the lane page.
create or replace view public.intl_lane_criteria with (security_invoker = true) as
select l.id as lane_id, l.kind, l.category_en, l.mode, l.freight_class, l.agent, l.weekly_quota,
       case l.mode when 'air'
         then jsonb_build_object('protocol', 'air 3 days',
                'daily_usd', intl_ls(l.id, 'air_daily_usd'), 'max_usd', intl_ls(l.id, 'air_max_usd'),
                'pass_orders', intl_ls(l.id, 'air_pass_orders'), 'days', intl_ls(l.id, 'air_max_days'))
         else jsonb_build_object('protocol', 'sea 3 + 4 days',
                'screen_orders', intl_ls(l.id, 'sea_screen_orders'), 'screen_spend_usd', intl_ls(l.id, 'sea_screen_spend_usd'),
                'pass_orders', intl_ls(l.id, 'sea_pass_orders'), 'order_days', intl_ls(l.id, 'sea_order_days'),
                'days', intl_ls(l.id, 'sea_days'), 'max_usd', intl_ls(l.id, 'sea_max_usd'))
       end || jsonb_build_object(
         'delivery_rate', intl_ls(l.id, 'delivery_rate'), 'roas_floor', intl_ls(l.id, 'roas_floor'),
         'max_reject_rate_after_test', round(intl_ls(l.id, 'max_test_reject_ratio') * (1 - intl_ls(l.id, 'delivery_rate')), 3),
         'freight_iqd', case l.mode when 'sea' then intl_s('freight_sea_cbm') || ' per CBM'
                          else intl_freight_iqd('air', 1, null, l.freight_class) || ' per kg' end) as criteria,
       l.intake_rules
from public.intl_lanes l;

-- ---------------------------------------------------------------------------
-- Intake: what the lane agents find.
-- ---------------------------------------------------------------------------
create table if not exists public.intl_intake (
  id                   uuid primary key default gen_random_uuid(),
  lane_id              text not null references public.intl_lanes (id),
  agent                text not null,
  source               text not null check (source in ('meta_ad_library', 'gulf_ads', 'tiktok', 'tiktok_shop', 'douyin', 'amazon',
                                                       'amazon_movers', 'aliexpress', 'competitor_store', '1688_hot',
                                                       'local_winner', 'partner', 'manual')),
  -- Ahead of the market: where the product is already proven, and how far it has reached Iraq.
  market_stage         text check (market_stage in ('not_in_iraq', 'early_iraq', 'crowded_iraq')),
  lead_markets         text[],           -- e.g. {CN, US, SA}: where it already sells
  iraq_sellers         integer,          -- Iraqi pages/stores seen selling it
  source_url           text,
  title_en             text not null,
  title_ar             text,
  image_url            text,
  competitor_price_iqd numeric,          -- what it sells for in Iraq (or the regional price), if seen
  signal               jsonb not null default '{}',   -- {"ads": 6, "days_running": 21, "views": 120000, ...}
  est_kg               numeric,
  est_dims_cm          numeric[],
  why                  text,             -- the agent's one-line case
  score                numeric,          -- agent score 0-100
  dedupe_key           text not null unique,
  matched_fid          text,             -- already in the Fedshi catalogue
  status               text not null default 'new' check (status in ('new', 'sourcing', 'offers_ready', 'no_offer',
                                                                     'rejected', 'queued', 'duplicate')),
  reject_reason        text,
  pipeline_id          uuid references public.intl_pipeline (id),
  created_at           timestamptz not null default now(),
  updated_at           timestamptz not null default now()
);
create index if not exists intl_intake_status_idx on public.intl_intake (status, lane_id);

-- ---------------------------------------------------------------------------
-- China offers: suggestions for each intake row.
-- ---------------------------------------------------------------------------
create table if not exists public.intl_offers (
  id              uuid primary key default gen_random_uuid(),
  intake_id       uuid not null references public.intl_intake (id) on delete cascade,
  source          text not null check (source in ('1688', 'alibaba', 'made_in_china', 'aliexpress', 'partner')),
  offer_url       text not null,
  offer_ref       text,
  title           text,
  image_url       text,
  supplier        text,
  supplier_years  numeric,
  supplier_rating numeric,             -- source's own score, 0-5
  is_factory      boolean,
  price_tiers     jsonb,               -- [{"min_qty": 2, "cny": 18.5}, ...] or [{"min_qty": 100, "usd": 2.6}]
  unit_price_cny  numeric,             -- price at our likely order size
  unit_price_usd  numeric,             -- when the source quotes USD (Alibaba, partner)
  moq             integer,
  unit_kg         numeric,
  dims_cm         numeric[],
  sold_30d        integer,
  repurchase_rate numeric,
  match_score     numeric check (match_score between 0 and 1),   -- same product as the intake row?
  fob_est_usd     numeric,
  gate            jsonb,
  rank            integer,
  created_at      timestamptz not null default now(),
  unique (intake_id, offer_url)
);

alter table public.intl_pipeline add column if not exists intake_id uuid references public.intl_intake (id);
alter table public.intl_pipeline add column if not exists offer_id  uuid references public.intl_offers (id);
alter table public.intl_tests    add column if not exists delivered integer;
alter table public.intl_tests    add column if not exists rejected  integer;

-- Estimated FOB from a China offer: USD price as quoted, or CNY / fx + export uplift (1688 is a domestic price).
create or replace function public.intl_offer_fob(_cny numeric, _usd numeric default null, _source text default '1688')
returns numeric language sql stable set search_path = public as $$
  select round(case
    when _usd is not null then _usd
    when _source = '1688' then _cny / intl_s('cny_per_usd') * (1 + intl_s('cn_fob_uplift'))
    else _cny / intl_s('cny_per_usd') end, 2)
$$;

-- The FOB to ask the partner for: 1688 price less the target discount; USD quotes as they are.
create or replace function public.intl_offer_ask_fob(_cny numeric, _usd numeric default null, _source text default '1688')
returns numeric language sql stable set search_path = public as $$
  select round(case
    when _usd is not null then _usd
    when _source = '1688' then _cny / intl_s('cny_per_usd') * (1 - intl_s('cn_fob_target_discount'))
    else _cny / intl_s('cny_per_usd') end, 2)
$$;

-- Lane rules for an intake row: returns null when it fits, else the reason.
create or replace function public.intl_intake_rule(_lane text, _title text, _kg numeric, _dims numeric[])
returns text language plpgsql stable set search_path = public as $$
declare
  r  jsonb := (select intake_rules from intl_lanes where id = _lane);
  m  text  := (select mode from intl_lanes where id = _lane);
  w  text;
  cbm numeric := case when array_length(_dims, 1) = 3 then _dims[1] * _dims[2] * _dims[3] / 1e6 end;
begin
  if r is null then return 'unknown lane'; end if;
  for w in select jsonb_array_elements_text(coalesce(r -> 'exclude', '[]')) loop
    if _title ilike '%' || w || '%' then return format('lane excludes "%s" (%s)', w, m); end if;
  end loop;
  if m = 'air' and r ? 'max_kg' and greatest(_kg, case when cbm is not null then cbm * 1e6 / intl_s('air_volumetric_divisor') end)
                                    > (r ->> 'max_kg')::numeric then
    return format('over %s kg billed for air', r ->> 'max_kg');
  end if;
  if m = 'sea' and r ? 'max_cbm_unit' and cbm > (r ->> 'max_cbm_unit')::numeric then
    return format('over %s CBM a unit', r ->> 'max_cbm_unit');
  end if;
  return null;
end $$;

-- Price an offer for its lane against the competitor price, and store the result.
create or replace function public.intl_offer_gate(_offer_id uuid) returns jsonb
language plpgsql set search_path = public as $$
declare
  o  intl_offers;
  i  intl_intake;
  l  intl_lanes;
  f  numeric;
  g  jsonb;
begin
  select * into o from intl_offers where id = _offer_id;
  select * into i from intl_intake where id = o.intake_id;
  select * into l from intl_lanes where id = i.lane_id;
  f := intl_offer_fob(o.unit_price_cny, o.unit_price_usd, o.source);
  g := intl_price_gate(f, l.mode, coalesce(o.unit_kg, i.est_kg),
                       case when array_length(coalesce(o.dims_cm, i.est_dims_cm), 1) = 3
                            then (select d[1] * d[2] * d[3] / 1e6 from (select coalesce(o.dims_cm, i.est_dims_cm) d) z) end,
                       l.freight_class, coalesce(o.dims_cm, i.est_dims_cm), i.competitor_price_iqd);
  if coalesce(o.match_score, 0) < intl_s('min_offer_match') then
    g := g || jsonb_build_object('ok', false, 'reason', 'not the same product (match ' || coalesce(o.match_score, 0) || ')');
  elsif o.moq is not null and o.moq > 2000 then
    g := g || jsonb_build_object('ok', false, 'reason', 'MOQ ' || o.moq || ' too high for a first order');
  end if;
  update intl_offers set fob_est_usd = f, gate = g where id = _offer_id;
  return g;
end $$;

-- Rank an intake row's offers and queue the best one that clears the gate for test approval.
create or replace function public.intl_rank_offers(_intake_id uuid, _by text default 'china-sourcer')
returns uuid language plpgsql set search_path = public as $$
declare
  i    intl_intake;
  l    intl_lanes;
  best intl_offers;
  pid  uuid;
  price numeric;
begin
  update intl_offers o set rank = r.rk
  from (select id, row_number() over (order by (gate ->> 'ok')::boolean desc nulls last, match_score desc nulls last,
                                               fob_est_usd asc nulls last, supplier_years desc nulls last) rk
        from intl_offers where intake_id = _intake_id) r
  where o.id = r.id;
  delete from intl_offers where intake_id = _intake_id and rank > intl_s('offers_per_intake');

  select * into i from intl_intake where id = _intake_id;
  select * into l from intl_lanes where id = i.lane_id;
  select * into best from intl_offers
   where intake_id = _intake_id and rank = 1 and coalesce((gate ->> 'ok')::boolean, false);
  if best.id is null then
    update intl_intake set status = 'no_offer', updated_at = now(),
           reject_reason = (select gate ->> 'reason' from intl_offers where intake_id = _intake_id and rank = 1)
     where id = _intake_id;
    return null;
  end if;

  price := coalesce(i.competitor_price_iqd, (best.gate ->> 'test_price_iqd')::numeric);
  perform set_config('intl.by', _by, true);
  perform set_config('intl.reason', 'China offer clears the gate: ' || (best.gate ->> 'reason'), true);
  insert into intl_pipeline (ref, name_en, name_ar, image_url, category, lane_id, funnel, stage, evidence, mode, freight_class,
                             fob_ref_usd, fob_ref_source, unit_kg, dims_cm, customer_price_iqd, customer_price_src,
                             commission_iqd, delivery_cost_iqd, target_fob_usd, intake_id, offer_id, item_fid, notes)
  values ('IN-' || upper(left(replace(i.id::text, '-', ''), 8)), i.title_en, i.title_ar, coalesce(i.image_url, best.image_url),
          l.category_ar, l.id, 'new_winner', 'awaiting_test_approval', 'none', l.mode, l.freight_class,
          best.fob_est_usd, case when best.source in ('1688', 'alibaba', 'partner') then best.source else 'manual' end,
          coalesce(best.unit_kg, i.est_kg), coalesce(best.dims_cm, i.est_dims_cm),
          price, case when i.competitor_price_iqd is not null then 'market_check' else 'test' end,
          0, intl_s('test_delivery_iqd'),
          least(intl_offer_ask_fob(best.unit_price_cny, best.unit_price_usd, best.source), (best.gate ->> 'target_fob_usd')::numeric),
          i.id, best.id, i.matched_fid, i.why)
  on conflict (ref) do update set offer_id = excluded.offer_id, fob_ref_usd = excluded.fob_ref_usd
  returning id into pid;
  update intl_intake set status = 'queued', pipeline_id = pid, updated_at = now() where id = _intake_id;
  return pid;
end $$;

-- ---------------------------------------------------------------------------
-- Human gate 1 and the test lifecycle.
-- ---------------------------------------------------------------------------

-- Approve a queued item for testing: opens the test with the lane's T.
create or replace function public.intl_approve_test(_pipeline_id uuid, _by text, _tester text default null,
                                                    _price_iqd numeric default null)
returns uuid language plpgsql set search_path = public as $$
declare
  p      intl_pipeline;
  landed numeric;
  price  numeric;
  profit numeric;
  tid    uuid;
begin
  select * into p from intl_pipeline where id = _pipeline_id for update;
  if p.stage <> 'awaiting_test_approval' then
    raise exception 'item % is %, not awaiting test approval', p.ref, p.stage;
  end if;
  landed := intl_landed_iqd(p.fob_ref_usd,
              intl_freight_iqd(p.mode, p.unit_kg,
                case when array_length(p.dims_cm, 1) = 3 then p.dims_cm[1] * p.dims_cm[2] * p.dims_cm[3] / 1e6 end,
                p.freight_class, p.dims_cm), p.mode);
  price  := coalesce(_price_iqd, p.customer_price_iqd, intl_test_price(landed));
  profit := intl_reseller_profit_iqd(price, landed, p.delivery_cost_iqd);   -- what a seller can spend on ads
  insert into intl_tests (pipeline_id, mode, price_iqd, landed_iqd, profit_iqd, t_usd, tester)
  values (p.id, case p.mode when 'sea' then 'sea' else 'air' end, price, round(landed), profit,
          intl_t_usd(profit, p.lane_id), _tester)
  returning id into tid;
  perform set_config('intl.by', _by, true);
  perform set_config('intl.reason', 'approved for test', true);
  update intl_pipeline set stage = 'testing', test_approved_by = _by, test_approved_at = now(), customer_price_iqd = price
   where id = p.id;
  return tid;
end $$;

-- Reject at any human gate.
create or replace function public.intl_drop(_pipeline_id uuid, _by text, _reason text)
returns void language plpgsql set search_path = public as $$
begin
  perform set_config('intl.by', _by, true);
  perform set_config('intl.reason', _reason, true);
  update intl_pipeline set stage = 'dropped', notes = concat_ws(' | ', notes, _reason) where id = _pipeline_id;
end $$;

-- Apply a test's verdict: pass -> 'passed' with the confirm CPO, stop -> 'test_failed'.
create or replace function public.intl_apply_verdict(_test_id uuid, _by text)
returns jsonb language plpgsql set search_path = public as $$
declare
  v jsonb := intl_test_verdict(_test_id);
  t intl_tests;
begin
  select * into t from intl_tests where id = _test_id;
  update intl_tests set verdict = v where id = _test_id;
  if t.status <> 'running' or v ->> 'verdict' = 'keep' then return v; end if;
  update intl_tests set status = case v ->> 'verdict' when 'pass' then 'passed' else 'stopped' end, decided_at = now()
   where id = _test_id;
  perform set_config('intl.by', _by, true);
  perform set_config('intl.reason', v ->> 'reason', true);
  update intl_pipeline set
    stage           = case v ->> 'verdict' when 'pass' then 'passed' else 'test_failed' end,
    evidence        = case when v ->> 'verdict' = 'pass' then t.mode || '_test' else evidence end,
    confirm_cpo_usd = case when v ->> 'verdict' = 'pass' then (v ->> 'cpo_usd')::numeric else confirm_cpo_usd end
  where id = t.pipeline_id;
  return v;
end $$;

-- Daily run over every running test: stores each verdict; applies pass/stop only when auto_apply_verdicts = 1.
create or replace function public.intl_run_verdicts(_by text default 'test-monitor')
returns table (test_id uuid, ref text, lane_id text, verdict jsonb, applied boolean)
language plpgsql set search_path = public as $$
declare r record; v jsonb; auto boolean := intl_s('auto_apply_verdicts') = 1;
begin
  for r in select t.id, p.ref, p.lane_id from intl_tests t join intl_pipeline p on p.id = t.pipeline_id
           where t.status = 'running' order by t.started_on loop
    if auto then
      v := intl_apply_verdict(r.id, _by);
    else
      v := intl_test_verdict(r.id);
      update intl_tests set verdict = v where id = r.id;
    end if;
    test_id := r.id; ref := r.ref; lane_id := r.lane_id; verdict := v;
    applied := auto and v ->> 'verdict' <> 'keep';
    return next;
  end loop;
end $$;

-- ---------------------------------------------------------------------------
-- PR list: everything that passed (tests, local graduates, proven winners), sized and flagged.
-- ---------------------------------------------------------------------------
create or replace view public.intl_pr_ready with (security_invoker = true) as
with base as (
  select p.*, coalesce(nullif(p.mode, 'undecided'), l.mode, 'air') as size_mode,
         coalesce(p.target_fob_usd, p.fob_ref_usd) as fob,
         intl_daily_speed(p.net_daily_sales, p.confirm_cpo_usd, null, p.lane_id) as speed,
         t.delivered, t.rejected, t.verdict as test_verdict,
         o.offer_url, o.source as offer_source
  from public.intl_pipeline p
  left join public.intl_lanes l on l.id = p.lane_id
  left join lateral (select * from public.intl_tests t where t.pipeline_id = p.id and t.status = 'passed'
                     order by t.decided_at desc limit 1) t on true
  left join public.intl_offers o on o.id = p.offer_id
  where p.stage = 'passed'
), sized as (
  select b.*, intl_size(case b.size_mode when 'split' then 'air' else b.size_mode end, b.speed, b.fob,
                        case when b.qty_override then b.qty end) as size
  from base b
)
select s.id as pipeline_id, s.ref, s.name_en, s.name_ar, s.image_url, s.lane_id, s.funnel, s.evidence,
       s.size_mode as mode, s.fob as fob_usd, s.customer_price_iqd, round(s.speed, 2) as net_daily_expected,
       (s.size ->> 'qty')::int as qty, (s.size ->> 'line_usd')::numeric as line_usd,
       (s.size ->> 'sold_out_day')::int as sold_out_day,
       array(select jsonb_array_elements_text(s.size -> 'flags'))
         || case when coalesce(s.delivered, 0) + coalesce(s.rejected, 0) >= intl_s('min_resolved_orders')
                  and s.rejected::numeric / (s.delivered + s.rejected)
                      > intl_ls(s.lane_id, 'max_test_reject_ratio') * (1 - intl_ls(s.lane_id, 'delivery_rate'))
                 then array['rejection_high'] else '{}'::text[] end
         || case when s.fob is null then array['no_fob'] else '{}'::text[] end
         || case when s.delivered is null and s.evidence in ('air_test', 'sea_test') then array['rejection_unknown'] else '{}'::text[] end
         as flags,
       s.test_verdict ->> 'reason' as test_result, (s.test_verdict ->> 'cpo_usd')::numeric as test_cpo_usd,
       s.offer_url, s.offer_source
from sized s;

-- Raise the partner request (human gate: whoever calls this approves the list).
-- Moves the chosen passed items to 'quote_requested' with their sized quantity and target FOB.
create or replace function public.intl_raise_pr(_batch text, _refs text[], _by text)
returns integer language plpgsql set search_path = public as $$
declare n integer;
begin
  perform set_config('intl.by', _by, true);
  perform set_config('intl.reason', 'on partner request ' || _batch, true);
  update intl_pipeline p set stage = 'quote_requested', batch = _batch,
         qty = r.qty, target_fob_usd = coalesce(p.target_fob_usd, r.fob_usd),
         mode = case when p.mode = 'undecided' then r.mode else p.mode end
    from intl_pr_ready r
   where r.pipeline_id = p.id and p.ref = any (_refs) and r.qty is not null;
  get diagnostics n = row_count;
  return n;
end $$;

-- The sheet the partner receives for a batch.
create or replace view public.intl_pr_sheet with (security_invoker = true) as
select p.batch, row_number() over (partition by p.batch order by p.lane_id, p.ref) as line,
       p.ref, p.name_en, p.name_ar, p.image_url, p.qty, p.target_fob_usd, p.mode, p.freight_class,
       o.offer_url as china_reference, round(p.qty * p.target_fob_usd) as line_usd
from public.intl_pipeline p left join public.intl_offers o on o.id = p.offer_id
where p.stage in ('quote_requested', 'awaiting_quote_approval') and p.batch is not null;

-- Partner quotes vs the 1688 price (target: 2-10% below). Once there are ~10 quotes, set cn_fob_uplift to the median.
create or replace view public.intl_fob_calibration with (security_invoker = true) as
with q as (
  select p.ref, p.lane_id, o.unit_price_cny, q.fob_usd,
         q.fob_usd / (o.unit_price_cny / intl_s('cny_per_usd')) - 1 as uplift
  from public.intl_quotes q
  join public.intl_pipeline p on p.id = q.pipeline_id
  join public.intl_offers o on o.id = p.offer_id
  where o.source = '1688' and o.unit_price_cny > 0
)
select count(*) as quotes,
       round(percentile_cont(0.5) within group (order by uplift)::numeric, 3) as median_uplift,
       round(min(uplift)::numeric, 3) as min_uplift, round(max(uplift)::numeric, 3) as max_uplift,
       intl_s('cn_fob_uplift') as current_setting
from q;

-- ---------------------------------------------------------------------------
-- Agent RPCs (x-sourcing-token header, same token as the daily scout).
-- ---------------------------------------------------------------------------

-- What each lane needs this week.
create or replace function public.intl_agent_lanes()
returns table (lane_id text, category_ar text, category_en text, mode text, freight_class text, agent text,
               quota integer, added_this_week bigint, intake_rules jsonb, seeds jsonb, recent_titles text[])
language plpgsql security definer set search_path = public as $$
begin
  perform _sourcing_check();
  return query
  select l.id, l.category_ar, l.category_en, l.mode, l.freight_class, l.agent, l.weekly_quota,
         (select count(*) from intl_intake i where i.lane_id = l.id and i.created_at > now() - interval '7 days'),
         l.intake_rules, l.seeds,
         array(select i.title_en from intl_intake i where i.lane_id = l.id order by i.created_at desc limit 50)
  from intl_lanes l where l.active order by l.id;
end $$;

-- Add intake rows for a lane. Each row: {source, source_url, title_en, title_ar, image_url, competitor_price_iqd,
-- signal, est_kg, est_dims_cm, why, score, matched_fid}. Duplicates and lane-rule misses are reported, not inserted as new.
create or replace function public.intl_agent_add_intake(_lane text, _agent text, _rows jsonb)
returns jsonb language plpgsql security definer set search_path = public as $$
declare
  r jsonb; k text; why_not text; added int := 0; dup int := 0; rej int := 0;
  dims numeric[];
begin
  perform _sourcing_check();
  if not exists (select 1 from intl_lanes where id = _lane and active) then raise exception 'unknown lane %', _lane; end if;
  for r in select * from jsonb_array_elements(_rows) loop
    k := lower(_lane || ':' || coalesce(nullif(r ->> 'source_url', ''), r ->> 'title_en'));
    if exists (select 1 from intl_intake where dedupe_key = k) then dup := dup + 1; continue; end if;
    dims := case when jsonb_typeof(r -> 'est_dims_cm') = 'array'
                 then array(select jsonb_array_elements_text(r -> 'est_dims_cm')::numeric) end;
    why_not := intl_intake_rule(_lane, r ->> 'title_en', (r ->> 'est_kg')::numeric, dims);
    insert into intl_intake (lane_id, agent, source, source_url, title_en, title_ar, image_url, competitor_price_iqd,
                             signal, est_kg, est_dims_cm, why, score, dedupe_key, matched_fid,
                             market_stage, lead_markets, iraq_sellers, status, reject_reason)
    values (_lane, _agent, r ->> 'source', r ->> 'source_url', r ->> 'title_en', r ->> 'title_ar', r ->> 'image_url',
            (r ->> 'competitor_price_iqd')::numeric, coalesce(r -> 'signal', '{}'), (r ->> 'est_kg')::numeric, dims,
            r ->> 'why', (r ->> 'score')::numeric, k, r ->> 'matched_fid',
            r ->> 'market_stage', case when jsonb_typeof(r -> 'lead_markets') = 'array'
                                       then array(select jsonb_array_elements_text(r -> 'lead_markets')) end,
            (r ->> 'iraq_sellers')::int,
            case when why_not is null then 'new' else 'rejected' end, why_not);
    if why_not is null then added := added + 1; else rej := rej + 1; end if;
  end loop;
  return jsonb_build_object('added', added, 'duplicates', dup, 'rejected_by_lane_rules', rej);
end $$;

-- Next intake rows for the China sourcer (marks them 'sourcing').
create or replace function public.intl_agent_next_to_source(_limit integer default 20)
returns setof public.intl_intake language plpgsql security definer set search_path = public as $$
begin
  perform _sourcing_check();
  return query
  update intl_intake i set status = 'sourcing', updated_at = now()
   where i.id in (select id from intl_intake where status = 'new'
                   order by coalesce(score, 0) + case market_stage when 'not_in_iraq' then intl_s('ahead_bonus')
                                                                   when 'early_iraq' then intl_s('ahead_bonus') / 2 else 0 end desc,
                            created_at
                   limit _limit)
  returning i.*;
end $$;

-- Add China offers for an intake row, price each through the lane, keep the best few,
-- and queue the best one that clears the gate for test approval. Each offer: {source, offer_url, offer_ref, title,
-- image_url, supplier, supplier_years, supplier_rating, is_factory, price_tiers, unit_price_cny | unit_price_usd, moq,
-- unit_kg, dims_cm, sold_30d, repurchase_rate, match_score}.
create or replace function public.intl_agent_add_offers(_intake_id uuid, _offers jsonb)
returns jsonb language plpgsql security definer set search_path = public as $$
declare r jsonb; oid uuid; pid uuid;
begin
  perform _sourcing_check();
  for r in select * from jsonb_array_elements(_offers) loop
    insert into intl_offers (intake_id, source, offer_url, offer_ref, title, image_url, supplier, supplier_years,
                             supplier_rating, is_factory, price_tiers, unit_price_cny, unit_price_usd, moq, unit_kg,
                             dims_cm, sold_30d, repurchase_rate, match_score)
    values (_intake_id, r ->> 'source', r ->> 'offer_url', r ->> 'offer_ref', r ->> 'title', r ->> 'image_url',
            r ->> 'supplier', (r ->> 'supplier_years')::numeric, (r ->> 'supplier_rating')::numeric,
            (r ->> 'is_factory')::boolean, r -> 'price_tiers', (r ->> 'unit_price_cny')::numeric,
            (r ->> 'unit_price_usd')::numeric, (r ->> 'moq')::int, (r ->> 'unit_kg')::numeric,
            case when jsonb_typeof(r -> 'dims_cm') = 'array' then array(select jsonb_array_elements_text(r -> 'dims_cm')::numeric) end,
            (r ->> 'sold_30d')::int, (r ->> 'repurchase_rate')::numeric, (r ->> 'match_score')::numeric)
    on conflict (intake_id, offer_url) do update set unit_price_cny = excluded.unit_price_cny,
           unit_price_usd = excluded.unit_price_usd, match_score = excluded.match_score
    returning id into oid;
    perform intl_offer_gate(oid);
  end loop;
  update intl_intake set status = 'offers_ready', updated_at = now() where id = _intake_id;
  pid := intl_rank_offers(_intake_id);
  return jsonb_build_object('queued_pipeline_id', pid,
           'offers', (select jsonb_agg(jsonb_build_object('rank', rank, 'source', source, 'fob_est_usd', fob_est_usd,
                                                          'ok', gate ->> 'ok', 'reason', gate ->> 'reason') order by rank)
                      from intl_offers where intake_id = _intake_id));
end $$;

-- Tests the monitor must collect numbers for.
create or replace function public.intl_agent_running_tests()
returns table (test_id uuid, ref text, name_en text, lane_id text, mode text, started_on date, tester text,
               meta_campaign_ids text[], t_usd numeric, days_loaded bigint)
language plpgsql security definer set search_path = public as $$
begin
  perform _sourcing_check();
  return query
  select t.id, p.ref, p.name_en, p.lane_id, t.mode, t.started_on, t.tester, t.meta_campaign_ids, t.t_usd,
         (select count(*) from intl_test_days d where d.test_id = t.id)
  from intl_tests t join intl_pipeline p on p.id = t.pipeline_id where t.status = 'running';
end $$;

-- One day of a test: spend from Meta Ads, orders from Fedshi.
create or replace function public.intl_agent_test_day(_test_id uuid, _day date, _spend_usd numeric, _orders integer,
                                                      _source text default 'meta')
returns void language plpgsql security definer set search_path = public as $$
begin
  perform _sourcing_check();
  insert into intl_test_days (test_id, day, spend_usd, orders, source) values (_test_id, _day, _spend_usd, _orders, _source)
  on conflict (test_id, day) do update set spend_usd = excluded.spend_usd, orders = excluded.orders,
                                           source = excluded.source, loaded_at = now();
end $$;

-- Delivery outcome of a test's orders, for the rejection check.
create or replace function public.intl_agent_test_outcome(_test_id uuid, _delivered integer, _rejected integer)
returns void language plpgsql security definer set search_path = public as $$
begin
  perform _sourcing_check();
  update intl_tests set delivered = _delivered, rejected = _rejected where id = _test_id;
end $$;

-- Daily verdicts for every running test.
create or replace function public.intl_agent_run_verdicts()
returns table (test_id uuid, ref text, lane_id text, verdict jsonb, applied boolean)
language plpgsql security definer set search_path = public as $$
begin
  perform _sourcing_check();
  return query select * from intl_run_verdicts('test-monitor');
end $$;

-- ---------------------------------------------------------------------------
-- Access
-- ---------------------------------------------------------------------------
alter table public.intl_intake enable row level security;
alter table public.intl_offers enable row level security;
do $$
declare t text;
begin
  foreach t in array array['intl_intake', 'intl_offers'] loop
    execute format('drop policy if exists %1$s_admin on public.%1$s', t);
    execute format('create policy %1$s_admin on public.%1$s for all to authenticated
                    using (public.has_role(auth.uid(), ''admin'')) with check (public.has_role(auth.uid(), ''admin''))', t);
  end loop;
end $$;

do $$
declare f text;
begin
  foreach f in array array['intl_agent_lanes()', 'intl_agent_add_intake(text, text, jsonb)', 'intl_agent_next_to_source(integer)',
                           'intl_agent_add_offers(uuid, jsonb)', 'intl_agent_running_tests()',
                           'intl_agent_test_day(uuid, date, numeric, integer, text)', 'intl_agent_test_outcome(uuid, integer, integer)',
                           'intl_agent_run_verdicts()'] loop
    execute format('revoke all on function public.%s from public', f);
    execute format('grant execute on function public.%s to anon, authenticated', f);
  end loop;
  -- Gate and lifecycle functions change data: app admins only (RLS applies, they run as the caller).
  foreach f in array array['intl_approve_test(uuid, text, text, numeric)', 'intl_drop(uuid, text, text)',
                           'intl_apply_verdict(uuid, text)', 'intl_run_verdicts(text)', 'intl_raise_pr(text, text[], text)',
                           'intl_rank_offers(uuid, text)', 'intl_offer_gate(uuid)'] loop
    execute format('revoke all on function public.%s from public', f);
    execute format('grant execute on function public.%s to authenticated', f);
  end loop;
end $$;
