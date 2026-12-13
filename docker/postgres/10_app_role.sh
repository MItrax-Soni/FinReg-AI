#!/bin/sh
# Creates the least-privilege application role used by the API at runtime.
# The migration/owner role (POSTGRES_USER) is a superuser and would bypass row-level security,
# so the API must connect as finreg_app (NOSUPERUSER NOBYPASSRLS) for RLS to apply.
set -e
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<SQL
DO \$\$ BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'finreg_app') THEN
    CREATE ROLE finreg_app LOGIN PASSWORD '${APP_DB_PASSWORD}' NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
  END IF;
END \$\$;
GRANT CONNECT ON DATABASE "$POSTGRES_DB" TO finreg_app;
GRANT USAGE ON SCHEMA public TO finreg_app;
ALTER DEFAULT PRIVILEGES FOR ROLE "$POSTGRES_USER" IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO finreg_app;
ALTER DEFAULT PRIVILEGES FOR ROLE "$POSTGRES_USER" IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO finreg_app;
SQL
