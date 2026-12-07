#!/usr/bin/env bash
# Run the migrations and rule tests on a throwaway local Postgres database.
# Needs a local server you can reach as the postgres user (e.g. apt-get install postgresql && service postgresql start).
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
db=intl_test_$$
psql_() { su postgres -c "psql -v ON_ERROR_STOP=1 -q $*"; }
psql_ "-c 'create database $db'"
trap 'psql_ "-c \"drop database if exists $db\""' EXIT
for f in "$here"/00_supabase_stubs.sql "$here"/../migrations/*.sql "$here"/[1-9]*_test.sql; do
  echo "== $(basename "$f")"
  su postgres -c "psql -v ON_ERROR_STOP=1 -q -o /dev/null -d $db -f '$f'" 2>&1 | sed 's/^psql:[^ ]* NOTICE:  /  /'
done
echo "all tests passed"
