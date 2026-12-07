-- International Supply Engine (China partner, sea + air) — phase 1: data model and rules.
-- Source of the rules: "International Supply Engine — China partner (sea + air)", 29 Nov 2026.
-- New objects only (prefix intl_); no existing table is changed.

-- ---------------------------------------------------------------------------
-- Settings: every number the rules use, editable without a migration.
-- ---------------------------------------------------------------------------
create table if not exists public.intl_settings (
  key   text primary key,
  value numeric not null,
  note  text
);

insert into public.intl_settings (key, value, note) values
  ('fx_iqd_per_usd',          1600,   'IQD per USD'),
  ('partner_fee',             0.05,   'Partner fee on FOB per unit'),
  ('freight_air_kg',          16500,  'Air, normal, IQD per kg, door to door'),
  ('freight_air_battery_kg',  20000,  'Air, battery, IQD per kg'),
  ('freight_air_medical_kg',  26000,  'Air, medical, IQD per kg'),
  ('freight_sea_cbm',         500000, 'Sea, IQD per CBM'),
  ('sea_landed_factor',       1.50,   'Fallback sea landed = FOB x fx x this, until weight/CBM are known (11 Nov estimate)'),
  ('air_volumetric_divisor',  5000,   'Air billed kg = max(kg, LxWxH cm / this)'),
  ('min_multiple',            3,      'Test price floor = this x landed'),
  ('reseller_profit_min',     14000,  'Minimum reseller commission per order, IQD (Ahmed, 7 Dec 2026)'),
  ('fedshi_margin',           0.30,   'Fedshi margin as a share of customer price'),
  ('price_round',             1000,   'Test prices are rounded up to this many IQD'),
  ('delivery_rate',           0.70,   'Placed orders that get delivered (COD)'),
  ('roas_floor',              1.5,    'Net ROAS profit floor'),
  ('repay_days',              150,    'Partner repaid this many days after the PO'),
  ('clear_days',              180,    'Every unit sold by this day after the PO'),
  ('transit_sea_days',        105,    'PO to warehouse by sea (90-120)'),
  ('transit_air_days',        21,     'PO to warehouse by air'),
  ('min_line_usd',            3000,   'Partner prefers lines of at least this'),
  ('qty_round',               100,    'Order quantities are rounded to this'),
  ('proven_speed_mult',       2,      'Proven items: size on net daily sales x this'),
  ('cpo_buffer',              1.3,    'Tested items: scale CPO = confirm CPO x this'),
  ('scale_daily_spend_usd',   60,     'ASSUMPTION: planned daily ad spend per item after landing, for sizing tested items'),
  ('air_daily_usd',           20,     'Air test daily budget'),
  ('air_max_usd',             60,     'Air test spend cap'),
  ('air_max_t_mult',          10,     'Air max spend = this x T (capped)'),
  ('air_pass_orders',         10,     'Air pass: orders'),
  ('air_max_days',            3,      'Air test length'),
  ('sea_daily_start_usd',     20,     'Sea test budget days 1-3'),
  ('sea_daily_max_usd',       60,     'Sea test max daily budget'),
  ('sea_budget_step',         1.5,    'Sea budget grows by this a day while CPO is on target'),
  ('sea_max_usd',             280,    'Sea test spend cap'),
  ('sea_max_t_mult',          15,     'Sea max spend = this x T (capped)'),
  ('sea_screen_days',         3,      'Sea screen length'),
  ('sea_screen_orders',       7,      'Sea screen: orders needed by the screen spend'),
  ('sea_screen_spend_usd',    60,     'Sea screen: spend by which the orders are needed'),
  ('sea_pass_orders',         15,     'Sea pass: pooled orders'),
  ('sea_days',                7,      'Sea test length'),
  ('sea_order_days',          5,      'Sea pass: days with orders'),
  ('sea_fade_ratio',          1.3,    'Sea pass: last-3-day CPO <= this x first-3-day CPO'),
  ('sea_confirm_cpo_ratio',   2,      'Sea confirm: stop if last 2 days CPO > this x screen CPO'),
  ('grad_pct',                0.60,   'Graduation: share of a local PO sold'),
  ('grad_days',               14,     'Graduation: within this many days'),
  ('grad_daily',              3,      'Graduation: net units a day')
on conflict (key) do nothing;

create or replace function public.intl_s(_key text) returns numeric
language sql stable set search_path = public as $$
  select value from public.intl_settings where key = _key
$$;

-- ---------------------------------------------------------------------------
-- Lanes: one per category x shipping type. Each lane has its own scout agent, intake rules
-- and test criteria; a criterion missing from the lane falls back to intl_settings.
-- Lanes are seeded in 002.
-- ---------------------------------------------------------------------------
create table if not exists public.intl_lanes (
  id            text primary key,                 -- e.g. 'electronics:air_battery'
  kind          text not null default 'core' check (kind in ('core', 'expansion', 'open')),
  category_ar   text not null,                    -- CategoryName in the assortment export
  category_en   text not null,
  mode          text not null check (mode in ('air', 'sea')),
  freight_class text not null default 'normal' check (freight_class in ('normal', 'battery', 'medical')),
  agent         text not null,                    -- scout agent that feeds the lane
  active        boolean not null default true,
  weekly_quota  integer not null default 10,      -- intake rows the agent should add a week
  criteria      jsonb not null default '{}',      -- test criteria overrides: {"delivery_rate": 0.62, ...}
  intake_rules  jsonb not null default '{}',      -- {"max_kg": 1, "max_cbm_unit": 0.02, "exclude": [...]}
  seeds         jsonb not null default '{}',      -- {"keywords_en": [...], "keywords_cn": [...], "sources": [...]}
  note          text
);

-- A rule number for a lane: the lane's override, else the global setting.
create or replace function public.intl_ls(_lane text, _key text) returns numeric
language sql stable set search_path = public as $$
  select coalesce((select (criteria ->> _key)::numeric from public.intl_lanes where id = _lane), intl_s(_key))
$$;

-- ---------------------------------------------------------------------------
-- Pipeline: one row per item, whichever funnel it came from.
-- ---------------------------------------------------------------------------
create table if not exists public.intl_pipeline (
  id                 uuid primary key default gen_random_uuid(),
  ref                text unique,                    -- Fedshi FID / partner ref / candidate id
  name_en            text not null,
  name_ar            text,
  image_url          text,
  category           text,
  lane_id            text references public.intl_lanes (id),
  funnel             text not null check (funnel in ('new_winner', 'graduation', 'partner_catalogue', 'white_label', 'legacy_list')),
  stage              text not null default 'candidate' check (stage in (
                       'candidate',               -- found, not yet priced
                       'gate_failed',             -- cannot reach 3-4x at a sellable price
                       'awaiting_test_approval',  -- human gate 1
                       'testing',
                       'test_failed',
                       'passed',                  -- proven or passed a test: ready to size
                       'quote_requested',         -- on the partner request
                       'awaiting_quote_approval', -- human gate 2
                       'quote_rejected',
                       'po_raised',
                       'in_transit',
                       'selling',
                       'cleared',
                       'dropped')),
  evidence           text check (evidence in ('none', 'own_history', 'air_test', 'sea_test', 'air_pilot', 'ghost_test')),
  mode               text not null default 'undecided' check (mode in ('undecided', 'air', 'sea', 'split')),
  freight_class      text not null default 'normal' check (freight_class in ('normal', 'battery', 'medical')),
  -- product facts
  fob_ref_usd        numeric,          -- reference FOB before the partner quotes
  fob_ref_source     text check (fob_ref_source in ('1688', 'alibaba', 'aliexpress_half', 'partner', 'local_po', 'manual')),
  unit_kg            numeric,
  unit_cbm           numeric,
  dims_cm            numeric[],        -- packed L, W, H
  -- demand and price
  customer_price_iqd numeric,          -- the price that sold (proven) or the test price
  customer_price_src text,             -- market_check / wholesale_plus / test / manual
  commission_iqd     numeric default 0,
  delivery_cost_iqd  numeric default 0,
  net_daily_sales    numeric,          -- proven: own history, net of returns
  confirm_cpo_usd    numeric,          -- tested: confirm-stage CPO
  -- partner request
  target_fob_usd     numeric,
  qty                integer,
  qty_override       boolean not null default false,
  batch              text,             -- e.g. 'PR-2026-12-06'
  -- links
  sourcing_candidate_id uuid,
  item_fid           text,
  -- human gates
  test_approved_by   text,
  test_approved_at   timestamptz,
  quote_approved_by  text,
  quote_approved_at  timestamptz,
  -- dates
  po_date            date,
  landed_date        date,
  flags              text[] not null default '{}',
  notes              text,
  created_at         timestamptz not null default now(),
  updated_at         timestamptz not null default now()
);

create index if not exists intl_pipeline_stage_idx on public.intl_pipeline (stage);
create index if not exists intl_pipeline_funnel_idx on public.intl_pipeline (funnel);

create table if not exists public.intl_stage_log (
  id          bigint generated always as identity primary key,
  pipeline_id uuid not null references public.intl_pipeline (id) on delete cascade,
  from_stage  text,
  to_stage    text not null,
  by_whom     text,
  reason      text,
  at          timestamptz not null default now()
);

create or replace function public.intl_pipeline_touch() returns trigger
language plpgsql set search_path = public as $$
begin
  new.updated_at := now();
  return new;
end $$;

-- Every stage change is logged. Who and why come from: set local intl.by = '...'; set local intl.reason = '...';
create or replace function public.intl_pipeline_log() returns trigger
language plpgsql set search_path = public as $$
begin
  if tg_op = 'INSERT' or new.stage is distinct from old.stage then
    insert into public.intl_stage_log (pipeline_id, from_stage, to_stage, by_whom, reason)
    values (new.id, case when tg_op = 'UPDATE' then old.stage end, new.stage,
            nullif(current_setting('intl.by', true), ''), nullif(current_setting('intl.reason', true), ''));
  end if;
  return null;
end $$;

drop trigger if exists intl_pipeline_touch on public.intl_pipeline;
create trigger intl_pipeline_touch before update on public.intl_pipeline
  for each row execute function public.intl_pipeline_touch();
drop trigger if exists intl_pipeline_log on public.intl_pipeline;
create trigger intl_pipeline_log after insert or update on public.intl_pipeline
  for each row execute function public.intl_pipeline_log();

-- Partner quotes: one row per quote received for a pipeline item.
create table if not exists public.intl_quotes (
  id               uuid primary key default gen_random_uuid(),
  pipeline_id      uuid not null references public.intl_pipeline (id) on delete cascade,
  fob_usd          numeric not null,
  moq              integer,
  lead_time_days   integer,
  units_per_carton integer,
  carton_cm        numeric[],
  carton_kg        numeric,
  remarks          text,
  received_at      timestamptz not null default now(),
  decision         text check (decision in ('approved', 'rejected', 'counter')),
  decided_by       text,
  decided_at       timestamptz
);

-- High-accuracy tests and their daily numbers.
create table if not exists public.intl_tests (
  id                uuid primary key default gen_random_uuid(),
  pipeline_id       uuid not null references public.intl_pipeline (id) on delete cascade,
  mode              text not null check (mode in ('air', 'sea')),
  price_iqd         numeric not null,
  landed_iqd        numeric not null,
  profit_iqd        numeric not null,   -- net profit per order
  t_usd             numeric not null,   -- max cost per order
  tester            text,
  meta_campaign_ids text[] not null default '{}',
  started_on        date not null default current_date,
  status            text not null default 'running' check (status in ('running', 'passed', 'stopped')),
  verdict           jsonb,
  decided_at        timestamptz,
  created_at        timestamptz not null default now()
);

create table if not exists public.intl_test_days (
  test_id   uuid not null references public.intl_tests (id) on delete cascade,
  day       date not null,
  spend_usd numeric not null default 0,
  orders    integer not null default 0,
  source    text not null default 'meta',
  loaded_at timestamptz not null default now(),
  primary key (test_id, day)
);

-- ---------------------------------------------------------------------------
-- Pricing chain
-- ---------------------------------------------------------------------------

-- Billed air kg: actual or volumetric, whichever is larger.
create or replace function public.intl_air_kg(_kg numeric, _dims numeric[]) returns numeric
language sql stable set search_path = public as $$
  select case
    when _dims is null or array_length(_dims, 1) <> 3 then _kg
    else greatest(coalesce(_kg, 0), _dims[1] * _dims[2] * _dims[3] / intl_s('air_volumetric_divisor'))
  end
$$;

-- Freight per unit, IQD, door to door. Null when the facts are missing.
create or replace function public.intl_freight_iqd(_mode text, _kg numeric, _cbm numeric,
                                                   _class text default 'normal', _dims numeric[] default null)
returns numeric language sql stable set search_path = public as $$
  select case _mode
    when 'air' then intl_air_kg(_kg, _dims) * intl_s(case _class when 'battery' then 'freight_air_battery_kg'
                                                                when 'medical' then 'freight_air_medical_kg'
                                                                else 'freight_air_kg' end)
    when 'sea' then _cbm * intl_s('freight_sea_cbm')
  end
$$;

-- Landed cost per unit, IQD. Sea without CBM falls back to the 1.50 factor.
create or replace function public.intl_landed_iqd(_fob_usd numeric, _freight_iqd numeric, _mode text default 'air')
returns numeric language sql stable set search_path = public as $$
  select case
    when _fob_usd is null then null
    when _freight_iqd is null and _mode = 'sea' then _fob_usd * intl_s('fx_iqd_per_usd') * intl_s('sea_landed_factor')
    when _freight_iqd is null then null
    else _fob_usd * intl_s('fx_iqd_per_usd') * (1 + intl_s('partner_fee')) + _freight_iqd
  end
$$;

-- Test price: P = max(3 x landed, (landed + reseller profit) / (1 - margin)), rounded up.
create or replace function public.intl_test_price(_landed numeric, _reseller_profit numeric default null)
returns numeric language sql stable set search_path = public as $$
  select ceil(greatest(intl_s('min_multiple') * _landed,
                       (_landed + coalesce(_reseller_profit, intl_s('reseller_profit_min'))) / (1 - intl_s('fedshi_margin')))
              / intl_s('price_round')) * intl_s('price_round')
$$;

-- Highest landed cost that still clears the gate at a given customer price.
create or replace function public.intl_max_landed(_price numeric, _reseller_profit numeric default null)
returns numeric language sql stable set search_path = public as $$
  select least(_price / intl_s('min_multiple'),
               _price * (1 - intl_s('fedshi_margin')) - coalesce(_reseller_profit, intl_s('reseller_profit_min')))
$$;

-- Target FOB for the partner, worked back from the price that sold. Null or <= 0 means no FOB works.
create or replace function public.intl_target_fob(_price numeric, _freight_iqd numeric, _mode text default 'air',
                                                  _reseller_profit numeric default null)
returns numeric language sql stable set search_path = public as $$
  select round(case
    when _freight_iqd is null and _mode = 'sea'
      then intl_max_landed(_price, _reseller_profit) / (intl_s('fx_iqd_per_usd') * intl_s('sea_landed_factor'))
    when _freight_iqd is null then null
    else (intl_max_landed(_price, _reseller_profit) - _freight_iqd) / (intl_s('fx_iqd_per_usd') * (1 + intl_s('partner_fee')))
  end, 2)
$$;

-- Wholesale and markdown floor (steps 7-8 of the chain).
create or replace function public.intl_wholesale(_landed numeric, _price numeric) returns numeric
language sql stable set search_path = public as $$
  select _landed + intl_s('fedshi_margin') * _price
$$;

-- The full price gate for one item, as one record the agents and pages can show.
create or replace function public.intl_price_gate(_fob_usd numeric, _mode text, _kg numeric, _cbm numeric,
                                                  _class text default 'normal', _dims numeric[] default null,
                                                  _customer_price numeric default null, _reseller_profit numeric default null)
returns jsonb language plpgsql stable set search_path = public as $$
declare
  f numeric := intl_freight_iqd(_mode, _kg, _cbm, _class, _dims);
  l numeric := intl_landed_iqd(_fob_usd, f, _mode);
  p numeric;
  t numeric;
begin
  if l is null then
    return jsonb_build_object('ok', null, 'reason', 'missing FOB or weight/CBM', 'freight_iqd', f);
  end if;
  p := intl_test_price(l, _reseller_profit);
  t := case when _customer_price is not null then intl_target_fob(_customer_price, f, _mode, _reseller_profit) end;
  return jsonb_build_object(
    'freight_iqd',     round(f),
    'landed_iqd',      round(l),
    'freight_assumed', f is null,                   -- sea factor used
    'test_price_iqd',  p,
    'multiple',        round(p / l, 2),
    'customer_price',  _customer_price,
    'ok',              case when _customer_price is null then true else _customer_price >= p end,
    'max_landed_iqd',  case when _customer_price is not null then round(intl_max_landed(_customer_price, _reseller_profit)) end,
    'target_fob_usd',  t,
    'fob_ok',          case when t is not null then _fob_usd <= t end,
    'reason',          case
                         when _customer_price is null then 'no customer price: test at the test price'
                         when t is not null and t <= 0 then 'no FOB works at this price'
                         when _customer_price < p then 'FOB too high for this price: ask for the target FOB'
                         else 'clears 3-4x' end);
end $$;

-- ---------------------------------------------------------------------------
-- Testing: profit per order, T, and the daily verdict.
-- ---------------------------------------------------------------------------
create or replace function public.intl_profit_iqd(_price numeric, _landed numeric, _commission numeric default 0,
                                                  _delivery numeric default 0)
returns numeric language sql immutable as $$
  select _price - _landed - coalesce(_commission, 0) - coalesce(_delivery, 0)
$$;

-- Reseller profit per order: customer price - Fedshi wholesale (landed + 30% of price) - delivery paid by the seller.
-- The price gate keeps it at least reseller_profit_min (14K). This is what a seller can spend on ads, so T is built on it.
create or replace function public.intl_reseller_profit_iqd(_price numeric, _landed numeric, _delivery numeric default 0)
returns numeric language sql stable set search_path = public as $$
  select _price * (1 - intl_s('fedshi_margin')) - _landed - coalesce(_delivery, 0)
$$;

-- T = profit per order (USD) x delivery rate / ROAS floor.
create or replace function public.intl_t_usd(_profit_iqd numeric, _lane text default null) returns numeric
language sql stable set search_path = public as $$
  select round(_profit_iqd / intl_s('fx_iqd_per_usd') * intl_ls(_lane, 'delivery_rate') / intl_ls(_lane, 'roas_floor'), 2)
$$;

-- Verdict from the daily numbers so far.
-- _days: jsonb array in date order, each {"spend": usd, "orders": n}. A partial current day may be included.
-- Returns {verdict: keep | stop | pass, reason, stage, totals, next_budget_usd, ...}.
-- _lane: the item's lane; its criteria override the global settings.
-- Net ROAS = orders x profit_usd x delivery / spend, and T = profit_usd x delivery / floor,
-- so ROAS >= floor is the same as CPO <= T.
create or replace function public.intl_test_verdict(_mode text, _t_usd numeric, _days jsonb, _lane text default null)
returns jsonb language plpgsql stable set search_path = public as $$
declare
  n        int := coalesce(jsonb_array_length(_days), 0);
  sp       numeric[] := '{}';
  ord      int[] := '{}';
  spend    numeric := 0;
  orders   int := 0;
  i        int;
  air_max  numeric := least(intl_ls(_lane, 'air_max_t_mult') * _t_usd, intl_ls(_lane, 'air_max_usd'));
  sea_max  numeric := least(intl_ls(_lane, 'sea_max_t_mult') * _t_usd, intl_ls(_lane, 'sea_max_usd'));
  mx       numeric;
  cpo      numeric;
  roas     numeric;
  screen_n int := intl_ls(_lane, 'sea_screen_days')::int;
  s_spend  numeric := 0; s_ord int := 0;
  l2_spend numeric; l2_ord int;
  f3_spend numeric; f3_ord int; l3_spend numeric; l3_ord int;
  days_with_orders int := 0;
  nb       numeric;
  v        text := 'keep';
  why      text := 'on track';
  stage    text;
begin
  for i in 0 .. n - 1 loop
    sp  := sp  || coalesce((_days -> i ->> 'spend')::numeric, 0);
    ord := ord || coalesce((_days -> i ->> 'orders')::int, 0);
  end loop;
  for i in 1 .. n loop
    spend := spend + sp[i];
    orders := orders + ord[i];
    if ord[i] > 0 then days_with_orders := days_with_orders + 1; end if;
  end loop;
  cpo  := case when orders > 0 then spend / orders end;
  roas := case when spend > 0 then orders * _t_usd * intl_ls(_lane, 'roas_floor') / spend end;

  if _mode = 'air' then
    mx := air_max; stage := 'air';
    if orders >= intl_ls(_lane, 'air_pass_orders') and cpo <= _t_usd then
      v := 'pass'; why := format('%s orders at CPO $%s <= T $%s', orders, round(cpo, 2), _t_usd);
    elsif orders >= 5 and cpo > _t_usd then
      v := 'stop'; why := format('CPO $%s above T $%s with %s orders', round(cpo, 2), _t_usd, orders);
    elsif spend >= 0.75 * mx and orders < 6 then
      v := 'stop'; why := format('%s orders at 75%% of max spend ($%s), need 6', orders, round(0.75 * mx, 2));
    elsif spend >= 0.50 * mx and orders < 3 then
      v := 'stop'; why := format('%s orders at 50%% of max spend ($%s), need 3', orders, round(0.50 * mx, 2));
    elsif spend >= 0.25 * mx and orders < 1 then
      v := 'stop'; why := format('no orders at 25%% of max spend ($%s)', round(0.25 * mx, 2));
    elsif spend >= mx then
      v := 'stop'; why := format('max spend $%s reached with %s orders', round(mx, 2), orders);
    elsif n >= intl_ls(_lane, 'air_max_days') then
      v := 'stop'; why := format('%s days without %s orders', n, intl_ls(_lane, 'air_pass_orders'));
    end if;
    nb := case when v = 'keep' then least(intl_ls(_lane, 'air_daily_usd'), mx - spend) end;

  elsif _mode = 'sea' then
    mx := sea_max;
    for i in 1 .. least(n, screen_n) loop s_spend := s_spend + sp[i]; s_ord := s_ord + ord[i]; end loop;

    if n <= screen_n then
      -- Screen: the air early stops, then 7+ orders by $60 to continue.
      stage := 'sea_screen';
      if orders >= 5 and cpo > _t_usd then
        v := 'stop'; why := format('screen: CPO $%s above T $%s with %s orders', round(cpo, 2), _t_usd, orders);
      elsif spend >= 0.75 * air_max and orders < 6 then
        v := 'stop'; why := format('screen: %s orders at $%s, need 6', orders, round(0.75 * air_max, 2));
      elsif spend >= 0.50 * air_max and orders < 3 then
        v := 'stop'; why := format('screen: %s orders at $%s, need 3', orders, round(0.50 * air_max, 2));
      elsif spend >= 0.25 * air_max and orders < 1 then
        v := 'stop'; why := format('screen: no orders at $%s', round(0.25 * air_max, 2));
      elsif (spend >= intl_ls(_lane, 'sea_screen_spend_usd') or n = screen_n) and orders < intl_ls(_lane, 'sea_screen_orders') then
        v := 'stop'; why := format('screen: %s orders by $%s, need %s to continue', orders, round(spend, 2), intl_ls(_lane, 'sea_screen_orders'));
      elsif n = screen_n then
        why := format('screen passed with %s orders (CPO $%s): start confirm', orders, round(cpo, 2));
      end if;
    else
      -- Confirm: days 4-7.
      stage := 'sea_confirm';
      l2_spend := sp[n] + sp[n - 1];
      l2_ord   := ord[n] + ord[n - 1];
      if ord[n] = 0 and ord[n - 1] = 0 then
        v := 'stop'; why := 'confirm: 2 days in a row with no orders';
      elsif l2_ord > 0 and s_ord > 0
            and l2_spend / l2_ord > intl_ls(_lane, 'sea_confirm_cpo_ratio') * (s_spend / s_ord) then
        v := 'stop'; why := format('confirm: last 2 days CPO $%s > %sx screen CPO $%s',
                                   round(l2_spend / l2_ord, 2), intl_ls(_lane, 'sea_confirm_cpo_ratio'), round(s_spend / s_ord, 2));
      elsif n >= intl_ls(_lane, 'sea_days') then
        f3_spend := sp[1] + sp[2] + sp[3];          f3_ord := ord[1] + ord[2] + ord[3];
        l3_spend := sp[n] + sp[n - 1] + sp[n - 2];  l3_ord := ord[n] + ord[n - 1] + ord[n - 2];
        if orders < intl_ls(_lane, 'sea_pass_orders') then
          v := 'stop'; why := format('%s pooled orders, need %s', orders, intl_ls(_lane, 'sea_pass_orders'));
        elsif cpo > _t_usd then
          v := 'stop'; why := format('CPO $%s above T $%s', round(cpo, 2), _t_usd);
        elsif days_with_orders < intl_ls(_lane, 'sea_order_days') then
          v := 'stop'; why := format('orders on %s of %s days, need %s', days_with_orders, n, intl_ls(_lane, 'sea_order_days'));
        elsif l3_ord = 0 or (l3_spend / l3_ord) > intl_ls(_lane, 'sea_fade_ratio') * (f3_spend / f3_ord) then
          v := 'stop'; why := format('demand fading: last-3-day CPO %s vs first-3-day CPO $%s',
                                     case when l3_ord = 0 then 'n/a (no orders)' else '$' || round(l3_spend / l3_ord, 2) end,
                                     round(f3_spend / f3_ord, 2));
        else
          v := 'pass'; why := format('%s orders over %s days at CPO $%s, orders on %s days, no fade',
                                     orders, n, round(cpo, 2), days_with_orders);
        end if;
      elsif spend >= mx then
        v := 'stop'; why := format('max spend $%s reached before day %s', round(mx, 2), intl_ls(_lane, 'sea_days'));
      end if;
    end if;

    -- Next day's budget: $20 for the screen, then +50% a day while yesterday's CPO is on target.
    if v = 'keep' then
      if n < screen_n then
        nb := intl_ls(_lane, 'sea_daily_start_usd');
      else
        nb := case when ord[n] > 0 and sp[n] / ord[n] <= _t_usd
                   then sp[n] * intl_ls(_lane, 'sea_budget_step') else sp[n] end;
        nb := least(greatest(nb, intl_ls(_lane, 'sea_daily_start_usd')), intl_ls(_lane, 'sea_daily_max_usd'), mx - spend);
      end if;
    end if;
  else
    raise exception 'mode must be air or sea';
  end if;

  return jsonb_build_object(
    'verdict', v, 'reason', why, 'stage', stage, 'days', n,
    'spend_usd', round(spend, 2), 'orders', orders,
    'cpo_usd', round(cpo, 2), 'net_roas', round(roas, 2),
    't_usd', _t_usd, 'lane', _lane, 'max_spend_usd', round(mx, 2),
    'next_budget_usd', round(nb, 2));
end $$;

-- Verdict for a stored test.
create or replace function public.intl_test_verdict(_test_id uuid) returns jsonb
language sql stable set search_path = public as $$
  select intl_test_verdict(t.mode, t.t_usd,
           coalesce((select jsonb_agg(jsonb_build_object('spend', d.spend_usd, 'orders', d.orders) order by d.day)
                     from intl_test_days d where d.test_id = t.id), '[]'::jsonb),
           p.lane_id)
  from intl_tests t join intl_pipeline p on p.id = t.pipeline_id where t.id = _test_id
$$;

-- ---------------------------------------------------------------------------
-- Quantity and line checks
-- ---------------------------------------------------------------------------

-- Expected net daily sales after landing.
-- Proven: own history x 2. Tested: planned spend / (confirm CPO x 1.3) x delivery rate.
create or replace function public.intl_daily_speed(_net_daily_hist numeric, _confirm_cpo_usd numeric,
                                                   _planned_spend_usd numeric default null, _lane text default null)
returns numeric language sql stable set search_path = public as $$
  select case
    when _net_daily_hist is not null then _net_daily_hist * intl_s('proven_speed_mult')
    when _confirm_cpo_usd > 0 then coalesce(_planned_spend_usd, intl_s('scale_daily_spend_usd'))
                                   / (_confirm_cpo_usd * intl_s('cpo_buffer')) * intl_ls(_lane, 'delivery_rate')
  end
$$;

-- Size a line: qty = speed x selling window to day 150, rounded to 100.
-- Pass _qty to check an override instead; it is flagged, never capped.
create or replace function public.intl_size(_mode text, _speed numeric, _fob_usd numeric, _qty integer default null)
returns jsonb language plpgsql stable set search_path = public as $$
declare
  transit numeric := case _mode when 'sea' then intl_s('transit_sea_days') else intl_s('transit_air_days') end;
  window_ numeric := intl_s('repay_days') - transit;
  q       integer;
  sell    numeric;
  line    numeric;
  fl      text[] := '{}';
begin
  if _speed is null or _speed <= 0 then
    return jsonb_build_object('qty', _qty, 'flags', array['no_speed']);
  end if;
  q := coalesce(_qty, greatest(intl_s('qty_round'),
                               round(_speed * window_ / intl_s('qty_round')) * intl_s('qty_round'))::int);
  sell := q / _speed;
  line := q * _fob_usd;
  if line < intl_s('min_line_usd') then fl := fl || 'under_min_line'::text; end if;
  if transit + sell > intl_s('clear_days') then fl := fl || 'past_day_180'::text;
  elsif transit + sell > intl_s('repay_days') then fl := fl || 'past_day_150'::text; end if;
  return jsonb_build_object(
    'mode', _mode, 'speed_per_day', round(_speed, 2), 'transit_days', transit, 'window_days', window_,
    'qty', q, 'line_usd', round(line, 2), 'days_to_sell', round(sell),
    'sold_out_day', round(transit + sell), 'flags', fl);
end $$;

-- Markdown step by days since landing.
create or replace function public.intl_markdown(_days_since_landing int, _full_price numeric, _landed numeric,
                                                _floor numeric)
returns jsonb language sql immutable as $$
  select case
    when _days_since_landing <= 20 then jsonb_build_object('phase', 'full', 'price', _full_price,
                                         'channels', 'retail ads + marketplace resellers')
    when _days_since_landing <= 35 then jsonb_build_object('phase', 'minus_15', 'price', round(_full_price * 0.85),
                                         'channels', '+ reseller push (bundles, campaigns)')
    when _days_since_landing <= 45 then jsonb_build_object('phase', 'two_x', 'price', greatest(round(_landed * 2), _floor),
                                         'channels', '+ wholesale')
    else jsonb_build_object('phase', 'floor', 'price', _floor, 'channels', 'clear everything before day 150')
  end
$$;

-- ---------------------------------------------------------------------------
-- Access: RLS on, admins read and write from the app; agents go through token RPCs (next migration).
-- ---------------------------------------------------------------------------
alter table public.intl_settings  enable row level security;
alter table public.intl_lanes     enable row level security;
alter table public.intl_pipeline  enable row level security;
alter table public.intl_stage_log enable row level security;
alter table public.intl_quotes    enable row level security;
alter table public.intl_tests     enable row level security;
alter table public.intl_test_days enable row level security;

do $$
declare t text;
begin
  foreach t in array array['intl_settings', 'intl_lanes', 'intl_pipeline', 'intl_stage_log', 'intl_quotes', 'intl_tests', 'intl_test_days'] loop
    execute format('drop policy if exists %1$s_admin on public.%1$s', t);
    execute format('create policy %1$s_admin on public.%1$s for all to authenticated
                    using (public.has_role(auth.uid(), ''admin'')) with check (public.has_role(auth.uid(), ''admin''))', t);
  end loop;
end $$;
