-- Additive, idempotent upgrade for customer accounts and role separation.
-- Run as the database owner on an existing persistent shop database.
-- Safe to run repeatedly: pre-existing staff users are promoted to 'admin'
-- ONLY when the auth."user".role column does not yet exist.

BEGIN;

ALTER TABLE public.customers ADD COLUMN IF NOT EXISTS auth_user_id TEXT;

DROP INDEX IF EXISTS public.customers_email_lower_idx;

CREATE UNIQUE INDEX IF NOT EXISTS customers_guest_email_lower_idx
    ON public.customers (lower(email)) WHERE auth_user_id IS NULL;

CREATE UNIQUE INDEX IF NOT EXISTS customers_auth_user_id_idx
    ON public.customers (auth_user_id) WHERE auth_user_id IS NOT NULL;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_catalog.pg_attribute a
        JOIN pg_catalog.pg_class c ON c.oid = a.attrelid
        JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'auth'
          AND c.relname = 'user'
          AND a.attname = 'role'
          AND a.attnum > 0
          AND NOT a.attisdropped
    ) THEN
        ALTER TABLE auth."user" ADD COLUMN "role" text;
        -- Every pre-upgrade user was a staff account created by create-admin.
        UPDATE auth."user" SET "role" = 'admin' WHERE "role" IS NULL;
        ALTER TABLE auth."user"
            ALTER COLUMN "role" SET DEFAULT 'customer',
            ALTER COLUMN "role" SET NOT NULL;
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM pg_catalog.pg_constraint con
        JOIN pg_catalog.pg_class c ON c.oid = con.conrelid
        JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'auth'
          AND c.relname = 'user'
          AND con.conname = 'user_role_valid'
    ) THEN
        ALTER TABLE auth."user"
            ADD CONSTRAINT user_role_valid CHECK ("role" IN ('customer', 'admin'));
    END IF;
END
$$;

COMMIT;
