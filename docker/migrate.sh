#!/bin/sh
# Applies supabase/migrations to the local docker-compose database, in filename order.
# Applied files are recorded in local_dev.migrations, so `docker compose up` a second time
# only applies new ones. Staging and production run `supabase db push` in CI instead.
set -eu

export PGPASSWORD="$POSTGRES_PASSWORD"
run_psql() { psql -v ON_ERROR_STOP=1 -q -h db -U postgres -d postgres "$@"; }

# Our migrations reference auth.users, which Auth finishes creating on its first start.
until run_psql -tAc "select to_regclass('auth.identities') is not null" 2>/dev/null | grep -q t; do
  echo "Waiting for Auth to create its tables..."
  sleep 2
done

run_psql <<'SQL'
create schema if not exists local_dev;
revoke all on schema local_dev from public;
create table if not exists local_dev.migrations (
  filename text primary key,
  applied_at timestamptz not null default now()
);
-- Hosted Supabase has this publication; the order-realtime migration adds a table to it.
do $$ begin
  if not exists (select 1 from pg_publication where pubname = 'supabase_realtime') then
    create publication supabase_realtime;
  end if;
end $$;
SQL

for file in /migrations/*.sql; do
  name="$(basename "$file")"
  if [ "$(run_psql -tAc "select 1 from local_dev.migrations where filename = '$name'")" = "1" ]; then
    continue
  fi
  echo "Applying $name"
  run_psql --single-transaction -f "$file" -c "insert into local_dev.migrations (filename) values ('$name')"
done

# Tell the REST API to reload its view of the tables and functions.
run_psql -c "notify pgrst, 'reload schema'"
echo "Migrations are up to date."
