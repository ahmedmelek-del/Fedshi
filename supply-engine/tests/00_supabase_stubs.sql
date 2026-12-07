-- Local stand-ins for what Supabase already has, so the migrations run on plain Postgres.
do $$ begin
  if not exists (select 1 from pg_roles where rolname = 'anon') then create role anon; end if;
end $$;
do $$ begin
  if not exists (select 1 from pg_roles where rolname = 'authenticated') then create role authenticated; end if;
end $$;
create schema if not exists auth;
create or replace function auth.uid() returns uuid language sql stable as $$ select null::uuid $$;
do $$ begin
  create type public.app_role as enum ('account_manager', 'admin', 'buyer', 'buyer_supervisor', 'reviewer', 'submitter', 'viewer');
exception when duplicate_object then null; end $$;
create or replace function public.has_role(_user_id uuid, _role public.app_role) returns boolean
language sql stable as $$ select false $$;
create or replace function public._sourcing_check() returns void language plpgsql as $$ begin end $$;
