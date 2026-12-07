-- Rule checks. Each line must return true; run with: bash supply-engine/tests/run.sh
create or replace function pg_temp.eq(label text, got anyelement, want anyelement) returns void language plpgsql as $$
begin
  if got is distinct from want then raise exception 'FAIL %: got %, want %', label, got, want; end if;
  raise notice 'ok  %', label;
end $$;

-- Pricing chain
select pg_temp.eq('landed air: $2 FOB, 0.5 kg', intl_landed_iqd(2, intl_freight_iqd('air', 0.5, null)), 2 * 1680 + 8250::numeric);
select pg_temp.eq('volumetric kg wins', intl_air_kg(0.3, array[30, 20, 10]::numeric[]), 1.2);
select pg_temp.eq('battery rate', intl_freight_iqd('air', 1, null, 'battery'), 20000::numeric);
select pg_temp.eq('sea no CBM: 1.50 factor', intl_landed_iqd(10, null, 'sea'), 24000.00::numeric);
select pg_temp.eq('sea with CBM', intl_landed_iqd(10, intl_freight_iqd('sea', null, 0.01), 'sea'), 16800 + 5000::numeric);
-- A 5K-landed item at 3x leaves the reseller too little, so it needs 5x+
select pg_temp.eq('cheap item: (5000+14000)/0.7 rounded up', intl_test_price(5000), 28000::numeric);
select pg_temp.eq('expensive item clears at 3x', intl_test_price(30000), 90000::numeric);
select pg_temp.eq('max landed at 35K: the 14K commission binds', intl_max_landed(35000), 10500::numeric);
select pg_temp.eq('max landed at 90K is price/3', intl_max_landed(90000), 30000::numeric);
select pg_temp.eq('target FOB at 35K, 8250 air freight', intl_target_fob(35000, 8250), round((10500 - 8250) / 1680.0, 2));
select pg_temp.eq('target FOB at 20K is negative (no room)', intl_target_fob(20000, 8250) < 0, true);
select pg_temp.eq('gate: price below test price fails', (intl_price_gate(5, 'air', 0.5, null, 'normal', null, 20000) ->> 'ok')::boolean, false);
select pg_temp.eq('gate: no customer price passes with test price', (intl_price_gate(2, 'air', 0.5, null) ->> 'test_price_iqd')::numeric, 37000::numeric);

-- T: doc example price 35K, landed 10K, commission 2K, delivery 5K -> profit 18K -> T ~ $5
select pg_temp.eq('profit', intl_profit_iqd(35000, 10000, 2000, 5000), 18000::numeric);
select pg_temp.eq('T', intl_t_usd(18000), 5.25);
select pg_temp.eq('reseller profit at 35K, landed 10K', intl_reseller_profit_iqd(35000, 10000), 14500::numeric);

-- Air test, T = $5 -> max spend $50; checkpoints at 12.5 / 25 / 37.5
select pg_temp.eq('air: no orders at $12.5 stops', intl_test_verdict('air', 5, '[{"spend":12.5,"orders":0}]') ->> 'verdict', 'stop');
select pg_temp.eq('air: 1 order at $12.5 keeps', intl_test_verdict('air', 5, '[{"spend":12.5,"orders":1}]') ->> 'verdict', 'keep');
select pg_temp.eq('air: 2 orders at $25 stops', intl_test_verdict('air', 5, '[{"spend":20,"orders":2},{"spend":5,"orders":0}]') ->> 'verdict', 'stop');
select pg_temp.eq('air: 10 orders at $30 fast pass', intl_test_verdict('air', 5, '[{"spend":20,"orders":6},{"spend":10,"orders":4}]') ->> 'verdict', 'pass');
select pg_temp.eq('air: 6 orders at $36 (CPO 6 > T 5) stops', intl_test_verdict('air', 5, '[{"spend":20,"orders":3},{"spend":16,"orders":3}]') ->> 'verdict', 'stop');
select pg_temp.eq('air: 3 days without 10 orders stops',
  intl_test_verdict('air', 8, '[{"spend":15,"orders":3},{"spend":15,"orders":3},{"spend":15,"orders":3}]') ->> 'verdict', 'stop');
select pg_temp.eq('air: cap at $60 for rich items', (intl_test_verdict('air', 12, '[]') ->> 'max_spend_usd')::numeric, 60::numeric);
select pg_temp.eq('air: next budget $20', (intl_test_verdict('air', 5, '[{"spend":12.5,"orders":2}]') ->> 'next_budget_usd')::numeric, 20::numeric);

-- Sea test, T = $10 -> max $150; screen uses air max $60
select pg_temp.eq('sea screen: 6 orders after 3 days stops',
  intl_test_verdict('sea', 10, '[{"spend":20,"orders":2},{"spend":20,"orders":2},{"spend":20,"orders":2}]') ->> 'verdict', 'stop');
select pg_temp.eq('sea screen: 8 orders after 3 days keeps',
  intl_test_verdict('sea', 10, '[{"spend":20,"orders":3},{"spend":20,"orders":3},{"spend":20,"orders":2}]') ->> 'verdict', 'keep');
select pg_temp.eq('sea: no fast pass on day 2 with 12 orders',
  intl_test_verdict('sea', 10, '[{"spend":20,"orders":6},{"spend":20,"orders":6}]') ->> 'verdict', 'keep');
select pg_temp.eq('sea: budget +50% after on-target day 4',
  (intl_test_verdict('sea', 10, '[{"spend":20,"orders":3},{"spend":20,"orders":3},{"spend":20,"orders":3},{"spend":20,"orders":3}]') ->> 'next_budget_usd')::numeric, 30::numeric);
select pg_temp.eq('sea confirm: 2 zero days stops',
  intl_test_verdict('sea', 10, '[{"spend":20,"orders":3},{"spend":20,"orders":3},{"spend":20,"orders":3},{"spend":20,"orders":0},{"spend":20,"orders":0}]') ->> 'verdict', 'stop');
select pg_temp.eq('sea confirm: CPO doubles stops',
  intl_test_verdict('sea', 20, '[{"spend":20,"orders":4},{"spend":20,"orders":4},{"spend":20,"orders":4},{"spend":30,"orders":1},{"spend":30,"orders":1}]') ->> 'verdict', 'stop');
select pg_temp.eq('sea: full 7-day pass',
  intl_test_verdict('sea', 10, '[{"spend":20,"orders":3},{"spend":20,"orders":3},{"spend":20,"orders":3},{"spend":30,"orders":4},{"spend":45,"orders":6},{"spend":60,"orders":8},{"spend":5,"orders":1}]') ->> 'verdict', 'pass');
select pg_temp.eq('sea: fading demand fails at day 7',
  intl_test_verdict('sea', 10, '[{"spend":20,"orders":4},{"spend":20,"orders":4},{"spend":20,"orders":4},{"spend":20,"orders":3},{"spend":20,"orders":2},{"spend":20,"orders":2},{"spend":20,"orders":2}]') ->> 'reason',
  'demand fading: last-3-day CPO $10.00 vs first-3-day CPO $5.00');

-- Sizing. Doc: 5/day x 2 x 45 days ~ 450 units by sea
select pg_temp.eq('sea qty for 5/day proven', (intl_size('sea', intl_daily_speed(5, null), 7) ->> 'qty')::int, 500);
select pg_temp.eq('air qty for 3/day proven', (intl_size('air', intl_daily_speed(3, null), 7) ->> 'qty')::int, 800);
select pg_temp.eq('small line flagged', intl_size('air', 1, 2) -> 'flags' ? 'under_min_line', true);
select pg_temp.eq('override past day 180 flagged', intl_size('sea', 5, 10, 600) -> 'flags' ? 'past_day_180', true);
select pg_temp.eq('tested speed from CPO', round(intl_daily_speed(null, 3), 2), round(60 / (3 * 1.3) * 0.7, 2));

-- Stage log
insert into intl_pipeline (ref, name_en, funnel) values ('T-1', 'test item', 'new_winner');
update intl_pipeline set stage = 'awaiting_test_approval' where ref = 'T-1';
select pg_temp.eq('stage log rows', (select count(*) from intl_stage_log l join intl_pipeline p on p.id = l.pipeline_id where p.ref = 'T-1'), 2::bigint);
