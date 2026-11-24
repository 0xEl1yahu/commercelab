"""Reset a dev or end-to-end database to the seed-42 demo data.

    uv run python -m scripts.reset_db                          # history ending yesterday (London)
    uv run python -m scripts.reset_db --end-date 2026-11-23    # a fixed end date

Checks that every manifest image is cached, then creates the database if it is
missing, creates the roles (roles.sql), applies commercelab/data/db.sql (which drops and recreates
every table, then grants),
and loads seed 42 with the cached stock-photo bytes in one transaction. A missing
image exits before the database is touched; run scripts.fetch_images first.

It refuses unless APP_ENV=demo and the database is named `commercelab` or ends in
`_e2e`. It never touches a shop's real database, nor the `_test` database that the
test suite rebuilds itself.
"""

import argparse
import sys
from datetime import date
from pathlib import Path

from psycopg import conninfo

from commercelab.config import settings
from commercelab.data import db
from scripts import image_manifest, seed

REPO_ROOT = Path(__file__).resolve().parents[1]
ROLES_FILE = REPO_ROOT / "commercelab" / "data" / "roles.sql"
SCHEMA_FILE = REPO_ROOT / "commercelab" / "data" / "db.sql"
SEED = 42


def allowed(dbname: str) -> bool:
    return dbname == "commercelab" or dbname.endswith("_e2e")


def apply_schema(conn) -> None:
    """Create the roles if missing, then rebuild the schema and its grants.

    Each file has its own transaction handling, so run this on an autocommit connection.
    """
    conn.execute(ROLES_FILE.read_text())
    conn.execute(SCHEMA_FILE.read_text())


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Reset a dev or e2e database to the demo data.")
    parser.add_argument("--end-date", type=date.fromisoformat, default=None,
                        help="last day of the history, YYYY-MM-DD (default: yesterday in London)")
    args = parser.parse_args(argv)

    dbname = conninfo.conninfo_to_dict(settings.database_url).get("dbname") or ""
    if settings.app_env != "demo" or not allowed(dbname):
        sys.exit(
            f"Refusing to reset {dbname!r}: APP_ENV must be 'demo' (it is {settings.app_env!r}) "
            "and the database must be named 'commercelab' or end in '_e2e'."
        )

    # Check every image before any database work, so a missing image leaves the database untouched.
    try:
        for images in image_manifest.load_manifest().values():
            for image in images:
                image_manifest.cached_bytes(image.sha256)
    except FileNotFoundError as exc:
        sys.exit(str(exc))

    db.create_database_if_missing(settings.database_url)
    # db.sql has its own BEGIN/COMMIT, so it runs on an autocommit connection, not inside a transaction.
    with db.connect() as conn:
        apply_schema(conn)

    end_date = args.end_date or seed.default_end_date()
    products, customers, data = seed.generate(SEED, end_date)
    with db.connect() as conn, conn.transaction():
        try:
            seed.write(conn, products, customers, data,
                       image_bytes=image_manifest.cached_bytes)
        except FileNotFoundError as exc:  # narrow backstop: the up-front check should have caught it
            sys.exit(str(exc))

    print(f"Reset {dbname}: schema applied, seeded (seed={SEED}, ending {end_date})")


if __name__ == "__main__":
    main()
