-- Apply as the shop database owner with app writers stopped.
-- Existing rows and identities are preserved.
BEGIN;
SET LOCAL search_path = public;

ALTER TABLE orders
    ADD COLUMN IF NOT EXISTS fulfilled_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS fulfilled_by TEXT,
    ADD COLUMN IF NOT EXISTS cancelled_at TIMESTAMPTZ;
ALTER TABLE orders
    DROP CONSTRAINT IF EXISTS orders_fulfilment_fields,
    DROP CONSTRAINT IF EXISTS orders_cancellation_fields;
ALTER TABLE orders
    ADD CONSTRAINT orders_fulfilment_fields CHECK (
        status = 'fulfilled' OR (fulfilled_at IS NULL AND fulfilled_by IS NULL)
    ),
    ADD CONSTRAINT orders_cancellation_fields CHECK (cancelled_at IS NULL OR status = 'cancelled');
UPDATE orders o SET cancelled_at = (
    SELECT max(updated_at) FROM payments p WHERE p.order_id = o.id AND p.status = 'failed'
)
WHERE o.status = 'cancelled' AND o.cancelled_at IS NULL
  AND NOT EXISTS (SELECT 1 FROM payments p WHERE p.order_id = o.id AND p.status = 'succeeded')
  AND EXISTS (SELECT 1 FROM payments p WHERE p.order_id = o.id AND p.status = 'failed');

ALTER TABLE payments ADD COLUMN IF NOT EXISTS simulated_charge_outcome TEXT
    CHECK (simulated_charge_outcome IN ('succeeded', 'failed'));

CREATE TABLE IF NOT EXISTS order_requests (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_id    BIGINT NOT NULL REFERENCES orders (id),
    client_key  UUID NOT NULL,
    kind        TEXT NOT NULL CHECK (kind IN ('cancel', 'refund')),
    reason      TEXT CHECK (reason IS NULL OR char_length(btrim(reason)) BETWEEN 1 AND 1000),
    status      TEXT NOT NULL DEFAULT 'open'
                CHECK (status IN ('open', 'withdrawn', 'approved', 'declined')),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    undo_until  TIMESTAMPTZ NOT NULL CHECK (undo_until >= created_at),
    decided_at  TIMESTAMPTZ,
    decided_by  TEXT,
    admin_note  TEXT CHECK (admin_note IS NULL OR char_length(admin_note) <= 500),
    UNIQUE (order_id, client_key),
    CHECK (kind <> 'refund' OR reason IS NOT NULL),
    CHECK ((status = 'open') = (decided_at IS NULL)),
    CHECK (status IN ('approved', 'declined') OR (decided_by IS NULL AND admin_note IS NULL))
);

CREATE UNIQUE INDEX IF NOT EXISTS order_requests_one_open_idx ON order_requests (order_id) WHERE status = 'open';
CREATE INDEX IF NOT EXISTS order_requests_history_idx ON order_requests (order_id, id DESC);

ALTER TABLE refunds
    ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS request_id BIGINT UNIQUE REFERENCES order_requests (id),
    ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT 'historical',
    ADD COLUMN IF NOT EXISTS created_by TEXT,
    ADD COLUMN IF NOT EXISTS attempt_no INTEGER NOT NULL DEFAULT 1 CHECK (attempt_no >= 1),
    ADD COLUMN IF NOT EXISTS provider_reference TEXT UNIQUE;
UPDATE refunds SET updated_at = created_at WHERE updated_at IS NULL;
ALTER TABLE refunds
    ALTER COLUMN updated_at SET DEFAULT now(),
    ALTER COLUMN updated_at SET NOT NULL,
    DROP CONSTRAINT IF EXISTS refunds_status_valid,
    DROP CONSTRAINT IF EXISTS refunds_origin_valid;
ALTER TABLE refunds
    ADD CONSTRAINT refunds_status_valid CHECK (status IN ('pending', 'succeeded', 'failed', 'unknown')),
    ADD CONSTRAINT refunds_origin_valid CHECK (
        (source = 'request' AND request_id IS NOT NULL AND created_by IS NULL AND reason IS NULL)
        OR (source = 'admin_cancel' AND request_id IS NULL AND created_by IS NOT NULL)
        OR (source IN ('late_charge', 'historical') AND request_id IS NULL AND created_by IS NULL)
    );
CREATE UNIQUE INDEX IF NOT EXISTS refunds_one_cancellation_idx
    ON refunds (payment_id) WHERE source IN ('admin_cancel', 'late_charge');

DROP TRIGGER IF EXISTS order_requests_activity ON order_requests;
CREATE TRIGGER order_requests_activity
    AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE ON order_requests
    FOR EACH STATEMENT EXECUTE FUNCTION notify_shop_activity();
GRANT SELECT, INSERT, UPDATE, DELETE ON order_requests TO commercelab_api;
GRANT USAGE, SELECT ON SEQUENCE order_requests_id_seq TO commercelab_api;

COMMIT;
