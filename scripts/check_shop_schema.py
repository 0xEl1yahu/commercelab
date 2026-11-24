"""Check that the restored public shop relations exist before starting the API."""

import sys

import psycopg

from commercelab.data.db import connect

# (schema, name) of every required table; product_availability is a view.
TABLES = {
    *(("public", name) for name in (
        "categories", "products", "images", "product_images", "collections",
        "collection_products", "customers", "orders", "order_items", "order_addresses",
        "inventory", "reservations", "stock_movements", "payments", "refunds",
    )),
    *(("auth", name) for name in ("user", "session", "account", "verification", "jwks")),
}


def missing_relations(conn: psycopg.Connection) -> tuple[str, ...]:
    rows = conn.execute(
        """
        SELECT n.nspname, c.relname, c.relkind::text
        FROM pg_catalog.pg_class AS c
        JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace
        WHERE n.nspname IN ('public', 'auth') AND c.relkind IN ('r', 'v')
        """
    )
    required = {(schema, name, "r") for schema, name in TABLES} | {("public", "product_availability", "v")}
    missing = required.difference(rows)
    # Public relations are named bare; the auth ones carry their schema.
    return tuple(sorted(name if schema == "public" else f"{schema}.{name}" for schema, name, _ in missing))


def main() -> None:
    try:
        with connect() as conn:
            missing = missing_relations(conn)
    except psycopg.Error:
        print("Unable to connect to or inspect the shop database. Check database settings.", file=sys.stderr)
        raise SystemExit(1) from None
    if missing:
        print(
            f"Missing shop relations: {', '.join(missing)}. "
            "Restore the existing shop database using the README transfer procedure.",
            file=sys.stderr,
        )
        raise SystemExit(1)


if __name__ == "__main__":
    main()
