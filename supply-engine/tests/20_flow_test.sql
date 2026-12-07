-- End-to-end flow: lane intake -> China offers -> test approval -> daily verdicts -> PR list -> partner request.
create or replace function pg_temp.eq(label text, got anyelement, want anyelement) returns void language plpgsql as $$
begin
  if got is distinct from want then raise exception 'FAIL %: got %, want %', label, got, want; end if;
  raise notice 'ok  %', label;
end $$;

-- Lanes and lane criteria
select pg_temp.eq('20 lanes seeded', (select count(*) from intl_lanes), 20::bigint);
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
select pg_temp.eq('sourcer picks up the new row', (select count(*) from intl_agent_next_to_source(10)), 1::bigint);

-- China offers: A fits, B is a different product, C is too expensive
select pg_temp.eq('1688 FOB estimate: 25 CNY', intl_offer_fob(25), 3.87);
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
select pg_temp.eq('asks for the China price, not the max FOB',
  (select target_fob_usd from intl_pipeline where name_en = 'Mini projector'), 3.87);

-- Gate 1 and the test
select pg_temp.eq('approve opens the test',
  intl_approve_test((select id from intl_pipeline where name_en = 'Mini projector'), 'Ahmed', 'tester-1') is not null, true);
select pg_temp.eq('test T with the electronics delivery rate',
  (select t.t_usd from intl_tests t join intl_pipeline p on p.id = t.pipeline_id where p.name_en = 'Mini projector'), 7.44);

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
  (select qty || ' ' || mode || ' ' || line_usd from intl_pr_ready where name_en = 'Mini projector'), '800 air 3096.00');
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
  '800 3.87 https://detail.1688.com/offer/A.html');
select pg_temp.eq('every stage logged',
  (select string_agg(to_stage, '>' order by l.id) from intl_stage_log l join intl_pipeline p on p.id = l.pipeline_id
   where p.name_en = 'Mini projector'), 'awaiting_test_approval>testing>passed>quote_requested');
