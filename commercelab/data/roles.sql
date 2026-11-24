-- Database roles for CommerceLab. Roles are cluster-wide, not per-database, so
-- this file only creates what is missing and is safe to run any number of times.
-- It runs before db.sql wherever db.sql runs (reset_db, the test fixture, the
-- reseed script); db.sql holds the GRANTs, so every reset rebuilds them.
--
--   commercelab_api   FastAPI: the shop's tables in schema public, nothing in auth.
--   commercelab_auth  Next.js (Better Auth): its own tables in schema auth, nothing in public.
--
-- No passwords here. Local PostgreSQL uses trust auth; in Docker the reseed
-- script sets them with ALTER ROLE ... PASSWORD from the environment.

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'commercelab_api') THEN
        CREATE ROLE commercelab_api LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
    END IF;
END
$$;

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'commercelab_auth') THEN
        CREATE ROLE commercelab_auth LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
    END IF;
END
$$;

-- Better Auth issues unqualified queries ("user", "session", ...); they land in schema auth.
ALTER ROLE commercelab_auth SET search_path = auth;
