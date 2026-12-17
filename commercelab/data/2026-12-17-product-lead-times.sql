-- Additive, idempotent upgrade adding supplier lead times to products.
-- Run as the database owner on an existing persistent shop database.
-- Safe to run repeatedly: category defaults are backfilled ONLY when
-- products.lead_time_days does not yet exist.

BEGIN;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_catalog.pg_attribute a
        JOIN pg_catalog.pg_class c ON c.oid = a.attrelid
        JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public'
          AND c.relname = 'products'
          AND a.attname = 'lead_time_days'
          AND a.attnum > 0
          AND NOT a.attisdropped
    ) THEN
        ALTER TABLE public.products ADD COLUMN lead_time_days INTEGER;
        UPDATE public.products
           SET lead_time_days = CASE category
               WHEN 'cables' THEN 5
               WHEN 'mice' THEN 5
               WHEN 'keyboards' THEN 5
               WHEN 'desk' THEN 7
               WHEN 'audio' THEN 7
               WHEN 'networking' THEN 7
               WHEN 'printers' THEN 10
               WHEN 'monitors' THEN 14
               WHEN 'laptops' THEN 14
               ELSE 7
           END
         WHERE lead_time_days IS NULL;
        ALTER TABLE public.products
            ALTER COLUMN lead_time_days SET DEFAULT 7,
            ALTER COLUMN lead_time_days SET NOT NULL;
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM pg_catalog.pg_constraint con
        JOIN pg_catalog.pg_class c ON c.oid = con.conrelid
        JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public'
          AND c.relname = 'products'
          AND con.conname = 'products_lead_time_days_check'
    ) THEN
        ALTER TABLE public.products
            ADD CONSTRAINT products_lead_time_days_check CHECK (lead_time_days > 0);
    END IF;
END
$$;

COMMIT;
