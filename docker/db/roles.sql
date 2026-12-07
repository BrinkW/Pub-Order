-- Runs once when the local database is created (docker-compose only).
-- The supabase/postgres image creates these roles without passwords; Auth and the REST API
-- log in as them, so give them the local POSTGRES_PASSWORD.
\set pgpass `echo "$POSTGRES_PASSWORD"`

ALTER USER authenticator WITH PASSWORD :'pgpass';
ALTER USER supabase_auth_admin WITH PASSWORD :'pgpass';
