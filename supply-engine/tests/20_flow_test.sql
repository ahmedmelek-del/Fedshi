-- End-to-end flow: lane intake -> China offers -> test approval -> daily verdicts -> PR list -> partner request.
create or replace function pg_temp.eq(label text, got anyelement, want anyelement) returns void language plpgsql as $$
begin
  if got is distinct from want then raise exception 'FAIL %: got %, want %', label, got, want; end if;
  raise notice 'ok  %', label;
end $$;

-- Lanes and lane criteria
select pg_temp.eq('40 lanes: 20 core, 18 expansion, 2 open',
  (select string_agg(kind || '=' || n, ' ' order by kind) from (select kind, count(*) n from intl_lanes group by kind) z),
  'core=20 expansion=18 open=2');
select pg_temp.eq('bulky sea lane: 0.25 CBM', intl_intake_rule('big_appliances:sea', 'Water dispenser', 20, array[40, 40, 100]::numeric[]), null::text);
select pg_temp.eq('normal sea lane: 0.09 CBM', intl_intake_rule('kitchen_appliances:sea', 'Big oven', 20, array[50, 50, 50]::numeric[]), 'over 0.09 CBM a unit');
select pg_temp.eq('air: 1.8 kg fits', intl_intake_rule('tools:air', 'Tool set', 1.8, null), null::text);
select pg_temp.eq('air: 2 kg too heavy', intl_intake_rule('tools:air', 'Tool set', 2, null), 'over 1.9 kg billed for air');
select pg_temp.eq('car lane T uses its delivery rate (0.61)', intl_t_usd(18000, 'car:air'), 4.58);
select pg_temp.eq('no lane: global 0.70', intl_t_usd(18000), 5.25);
select pg_temp.eq('sea lane runs the sea protocol',
  (select criteria ->> 'protocol' from intl_lane_criteria where lane_id = 'furniture:sea'), 'sea 3 + 4 days');
select pg_temp.eq('battery lane freight 20,000/kg',
  (select criteria ->> 'freight_iqd' from intl_lane_criteria where lane_id = 'electronics:air_battery'), '20000 per kg');

-- Intake from a lane agent: one fits, one is a spray (excluded), one is too heavy for air
select pg_temp.eq('intake: 1 added, 2 rejected by lane rules',
  intl_agent_add_intake('electronics:air_battery', 'scout-electronics-air_battery', '[
    {"source": "meta_ad_library", "source_url": "https://example.com/ad/1", "title_en": "Mini projector", "est_kg": 0.3,
     "est_dims_cm": [15, 10, 5], "competitor_price_iqd": 45000, "score": 80, "why": "6 ads, 21 days running"},
    {"source": "tiktok", "source_url": "https://example.com/v/2", "title_en": "Screen cleaner spray", "est_kg": 0.2},
    {"source": "amazon", "source_url": "https://example.com/p/3", "title_en": "Desk speaker", "est_kg": 1.5}
  ]'::jsonb), '{"added": 1, "duplicates": 0, "rejected_by_lane_rules": 2}'::jsonb);
select pg_temp.eq('intake: same ad again is a duplicate',
  intl_agent_add_intake('electronics:air_battery', 'scout', '[{"source": "meta_ad_library",
    "source_url": "https://example.com/ad/1", "title_en": "Mini projector"}]'::jsonb) ->> 'duplicates', '1');
select intl_agent_add_intake('open:air', 'trend-radar', '[
  {"source": "douyin", "source_url": "https://example.com/dy/9", "title_en": "Self-adhesive cable organizer clip", "est_kg": 0.1,
   "score": 70, "market_stage": "not_in_iraq", "lead_markets": ["CN", "US"], "iraq_sellers": 0}]'::jsonb);
select pg_temp.eq('ahead-of-market find is sourced first (70 + 15 beats 80)',
  (select title_en from intl_agent_next_to_source(1)), 'Self-adhesive cable organizer clip');
select pg_temp.eq('lead markets stored', (select lead_markets from intl_intake where source = 'douyin'), array['CN', 'US']);
select pg_temp.eq('sourcer picks up the next row', (select count(*) from intl_agent_next_to_source(10)), 1::bigint);

-- China offers: A fits, B is a different product, C is too expensive
select pg_temp.eq('gate FOB: 25 CNY at 6.65, 2% below 1688', intl_offer_fob(25), 3.68);
select pg_temp.eq('ask FOB: 10% below 1688', intl_offer_ask_fob(25), 3.38);
select pg_temp.eq('offers: A queued for test approval',
  (intl_agent_add_offers((select id from intl_intake where title_en = 'Mini projector'), '[
    {"source": "1688", "offer_url": "https://detail.1688.com/offer/A.html", "unit_price_cny": 25, "unit_kg": 0.3,
     "dims_cm": [15, 10, 5], "match_score": 0.9, "supplier_years": 6, "moq": 50},
    {"source": "1688", "offer_url": "https://detail.1688.com/offer/B.html", "unit_price_cny": 15, "unit_kg": 0.3,
     "match_score": 0.4},
    {"source": "alibaba", "offer_url": "https://www.alibaba.com/product-detail/C.html", "unit_price_usd": 14, "unit_kg": 0.3,
     "match_score": 0.95}
  ]'::jsonb) -> 'queued_pipeline_id') is not null, true);
select pg_temp.eq('offer B fails on match', (select gate ->> 'reason' from intl_offers where offer_url like '%/B.html'),
  'not the same product (match 0.4)');
select pg_temp.eq('offer C fails on price', (select (gate ->> 'ok')::boolean from intl_offers where offer_url like '%/C.html'), false);
select pg_temp.eq('pipeline row waits for gate 1',
  (select stage from intl_pipeline where name_en = 'Mini projector'), 'awaiting_test_approval');
select pg_temp.eq('asks for 10% under 1688, not the max FOB',
  (select target_fob_usd from intl_pipeline where name_en = 'Mini projector'), 3.38);

-- Gate 1 and the test
select pg_temp.eq('approve opens the test',
  intl_approve_test((select id from intl_pipeline where name_en = 'Mini projector'), 'Ahmed', 'tester-1') is not null, true);
select pg_temp.eq('T from reseller profit (45K x 0.7 - landed) and electronics delivery rate',
  (select t.t_usd from intl_tests t join intl_pipeline p on p.id = t.pipeline_id where p.name_en = 'Mini projector'), 5.63);

select intl_agent_test_day(t.id, d.day, d.spend, d.orders)
from intl_tests t join intl_pipeline p on p.id = t.pipeline_id,
     (values (date '2026-12-01', 20, 4), (date '2026-12-02', 20, 4), (date '2026-12-03', 15, 3)) d(day, spend, orders)
where p.name_en = 'Mini projector';

select pg_temp.eq('monitor: pass suggested, not applied',
  (select verdict ->> 'verdict' || '/' || applied from intl_agent_run_verdicts()), 'pass/false');
select pg_temp.eq('still testing until a person confirms',
  (select stage from intl_pipeline where name_en = 'Mini projector'), 'testing');
select pg_temp.eq('confirm the pass',
  intl_apply_verdict((select t.id from intl_tests t join intl_pipeline p on p.id = t.pipeline_id
                      where p.name_en = 'Mini projector'), 'Ahmed') ->> 'verdict', 'pass');
select pg_temp.eq('passed with confirm CPO', (select stage || ' ' || confirm_cpo_usd from intl_pipeline
  where name_en = 'Mini projector'), 'passed 5.00');

-- PR list
select pg_temp.eq('sized from the test CPO: 800 by air',
  (select qty || ' ' || mode || ' ' || line_usd from intl_pr_ready where name_en = 'Mini projector'), '800 air 2704.00');
select pg_temp.eq('rejection not known yet',
  (select 'rejection_unknown' = any (flags) from intl_pr_ready where name_en = 'Mini projector'), true);
select intl_agent_test_outcome(t.id, 6, 5) from intl_tests t join intl_pipeline p on p.id = t.pipeline_id
 where p.name_en = 'Mini projector';
select pg_temp.eq('5 of 11 rejected is above 1.25 x 30%',
  (select 'rejection_high' = any (flags) from intl_pr_ready where name_en = 'Mini projector'), true);

select pg_temp.eq('raise the partner request',
  intl_raise_pr('PR-TEST', array[(select ref from intl_pipeline where name_en = 'Mini projector')], 'Ahmed'), 1);
select pg_temp.eq('partner sheet line with the China reference',
  (select qty || ' ' || target_fob_usd || ' ' || china_reference from intl_pr_sheet where batch = 'PR-TEST'),
  '800 3.38 https://detail.1688.com/offer/A.html');
select pg_temp.eq('every stage logged',
  (select string_agg(to_stage, '>' order by l.id) from intl_stage_log l join intl_pipeline p on p.id = l.pipeline_id
   where p.name_en = 'Mini projector'), 'awaiting_test_approval>testing>passed>quote_requested');
