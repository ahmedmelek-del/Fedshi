-- Buyers see and change only their own suggestion data (17 Dec 2026, Ahmed's request).
-- Applies only to users whose ONLY role is 'buyer'. Admins, reviewers, supervisors, account managers,
-- edge functions (service role) and SECURITY DEFINER triggers/gate jobs are not affected.
-- Implemented as RESTRICTIVE policies added next to the existing ones, so removing them restores the old rules
-- (see the rollback block at the end).

create or replace function public.is_buyer_only()
returns boolean language sql stable security definer set search_path = public as $$
  select exists (select 1 from user_roles where user_id = auth.uid() and role = 'buyer')
     and not exists (select 1 from user_roles where user_id = auth.uid() and role <> 'buyer');
$$;

create or replace function public.buyer_owns_suggestion(_sid uuid)
returns boolean language sql stable security definer set search_path = public as $$
  select exists (select 1 from buyer_suggestions where id = _sid and submitted_by = auth.uid());
$$;

create or replace function public.buyer_owns_input(_iid uuid)
returns boolean language sql stable security definer set search_path = public as $$
  select exists (
    select 1 from inputs i
    where i.id = _iid
      and (i.submitted_by = auth.uid()
           or exists (select 1 from buyer_suggestions bs where bs.id = i.source_record_id and bs.submitted_by = auth.uid())));
$$;

create or replace function public.buyer_owns_po(_po uuid)
returns boolean language sql stable security definer set search_path = public as $$
  select exists (select 1 from purchase_orders po where po.id = _po and public.buyer_owns_input(po.input_id));
$$;

create or replace function public.buyer_owns_ghost_test(_gt uuid)
returns boolean language sql stable security definer set search_path = public as $$
  select exists (select 1 from ghost_tests g where g.id = _gt and public.buyer_owns_suggestion(g.suggestion_ticket_id));
$$;

revoke all on function public.is_buyer_only(), public.buyer_owns_suggestion(uuid), public.buyer_owns_input(uuid),
  public.buyer_owns_po(uuid), public.buyer_owns_ghost_test(uuid) from public, anon;
grant execute on function public.is_buyer_only(), public.buyer_owns_suggestion(uuid), public.buyer_owns_input(uuid),
  public.buyer_owns_po(uuid), public.buyer_owns_ghost_test(uuid) to authenticated;

-- buyer_suggestions: own rows only (read and edit)
create policy "Buyers read own suggestions" on public.buyer_suggestions as restrictive for select to authenticated
  using (not (select public.is_buyer_only()) or submitted_by = (select auth.uid()));
create policy "Buyers edit own suggestions" on public.buyer_suggestions as restrictive for update to authenticated
  using (not (select public.is_buyer_only()) or submitted_by = (select auth.uid()))
  with check (not (select public.is_buyer_only()) or submitted_by = (select auth.uid()));

-- inputs: own inputs, plus account-manager request inputs (Market Check needs them); edit own only
create policy "Buyers read own inputs and requests" on public.inputs as restrictive for select to authenticated
  using (not (select public.is_buyer_only()) or submitted_by = (select auth.uid()) or source_table = 'item_requests');
create policy "Buyers edit own inputs" on public.inputs as restrictive for update to authenticated
  using (not (select public.is_buyer_only()) or submitted_by = (select auth.uid()))
  with check (not (select public.is_buyer_only()) or submitted_by = (select auth.uid()));

-- review_scores: scores of own suggestions only
create policy "Buyers read own scores" on public.review_scores as restrictive for select to authenticated
  using (not (select public.is_buyer_only()) or public.buyer_owns_suggestion(suggestion_id));

-- purchase_orders: PRs on own suggestions only; buyers never create or change PRs
create policy "Buyers read own PRs" on public.purchase_orders as restrictive for select to authenticated
  using (not (select public.is_buyer_only()) or public.buyer_owns_input(input_id));
create policy "Buyers cannot create PRs" on public.purchase_orders as restrictive for insert to authenticated
  with check (not (select public.is_buyer_only()));
create policy "Buyers cannot change PRs" on public.purchase_orders as restrictive for update to authenticated
  using (not (select public.is_buyer_only()));
create policy "Buyers read own PR dates" on public.po_status_timestamps as restrictive for select to authenticated
  using (not (select public.is_buyer_only()) or public.buyer_owns_po(po_id));
create policy "Buyers cannot write PR dates" on public.po_status_timestamps as restrictive for insert to authenticated
  with check (not (select public.is_buyer_only()));

-- ghost tests and results: own suggestions only; buyers never change tests
create policy "Buyers read own ghost tests" on public.ghost_tests as restrictive for select to authenticated
  using (not (select public.is_buyer_only()) or public.buyer_owns_suggestion(suggestion_ticket_id));
create policy "Buyers cannot create ghost tests" on public.ghost_tests as restrictive for insert to authenticated
  with check (not (select public.is_buyer_only()));
create policy "Buyers cannot change ghost tests" on public.ghost_tests as restrictive for update to authenticated
  using (not (select public.is_buyer_only()));
create policy "Buyers cannot delete ghost tests" on public.ghost_tests as restrictive for delete to authenticated
  using (not (select public.is_buyer_only()));
create policy "Buyers read own test results" on public.ghost_test_reseller_results as restrictive for select to authenticated
  using (not (select public.is_buyer_only()) or public.buyer_owns_ghost_test(ghost_test_id));

-- gate events and status history: own suggestions only
create policy "Buyers read own gate events" on public.suggestion_gate_events as restrictive for select to authenticated
  using (not (select public.is_buyer_only()) or public.buyer_owns_suggestion(ticket_id));
create policy "Buyers read own status log" on public.buyer_suggestion_status_log as restrictive for select to authenticated
  using (not (select public.is_buyer_only()) or public.buyer_owns_suggestion(ticket_id));

-- Rollback (restores the previous rules):
-- drop policy "Buyers read own suggestions" on public.buyer_suggestions;
-- drop policy "Buyers edit own suggestions" on public.buyer_suggestions;
-- drop policy "Buyers read own inputs and requests" on public.inputs;
-- drop policy "Buyers edit own inputs" on public.inputs;
-- drop policy "Buyers read own scores" on public.review_scores;
-- drop policy "Buyers read own PRs" on public.purchase_orders;
-- drop policy "Buyers cannot create PRs" on public.purchase_orders;
-- drop policy "Buyers cannot change PRs" on public.purchase_orders;
-- drop policy "Buyers read own PR dates" on public.po_status_timestamps;
-- drop policy "Buyers cannot write PR dates" on public.po_status_timestamps;
-- drop policy "Buyers read own ghost tests" on public.ghost_tests;
-- drop policy "Buyers cannot create ghost tests" on public.ghost_tests;
-- drop policy "Buyers cannot change ghost tests" on public.ghost_tests;
-- drop policy "Buyers cannot delete ghost tests" on public.ghost_tests;
-- drop policy "Buyers read own test results" on public.ghost_test_reseller_results;
-- drop policy "Buyers read own gate events" on public.suggestion_gate_events;
-- drop policy "Buyers read own status log" on public.buyer_suggestion_status_log;
