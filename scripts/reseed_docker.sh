#!/usr/bin/env bash
# One-off: rebuild the native `commercelab` database from the committed generator, create the
# first admin, and REPLACE the Docker Compose database with a copy of it.
#
#   bash scripts/reseed_docker.sh [--dry-run] --admin <username>
#
# Run from the repo root, with COMMERCE_DB_PASSWORD, COMMERCE_API_DB_PASSWORD and
# COMMERCE_AUTH_DB_PASSWORD and BETTER_AUTH_SECRET set in .env or the environment. --dry-run prints the steps and
# touches nothing. Overrides: NATIVE_DSN, NATIVE_AUTH_DSN, RESEED_ENV_FILE.
set -euo pipefail

DRY=0
ADMIN=""
while (($#)); do
    case "$1" in
        --dry-run) DRY=1 ;;
        --admin) ADMIN="${2:-}"; shift ;;
        *) echo "Unknown argument: $1" >&2; exit 2 ;;
    esac
    shift
done
[[ -n "$ADMIN" ]] || { echo "Usage: reseed_docker.sh [--dry-run] --admin <username>" >&2; exit 2; }

env_file="${RESEED_ENV_FILE:-.env}"
if [[ -f "$env_file" ]]; then set -a; . "$env_file"; set +a; fi

NATIVE_DSN="${NATIVE_DSN:-postgresql://localhost/commercelab}"
NATIVE_AUTH_DSN="${NATIVE_AUTH_DSN:-postgresql://commercelab_auth@localhost/commercelab}"
DUMP="${TMPDIR:-/tmp}/commercelab-reseed-$(date +%s).dump"

if ((DRY)); then
    cat <<STEPS
Dry run. Nothing will be touched. The real run would:
 1. Check the repo root, that the Compose db is running, and ask you to type 'replace'.
 2. In the Compose db: apply commercelab/data/roles.sql, then ALTER ROLE ... PASSWORD for
    commercelab_api and commercelab_auth (from COMMERCE_API_DB_PASSWORD, COMMERCE_AUTH_DB_PASSWORD).
 3. Run uv run python -m scripts.reset_db on the native database.
 4. Run npm --prefix frontend run create-admin -- --username "$ADMIN" (asks for a password).
 5. pg_dump -Fc the native database to $DUMP
 6. docker compose stop web api, and pg_dump -Fc the current Compose database to a file
    (printed) as insurance for orders placed in Docker.
 7. Drop schemas auth and public in the Compose database, recreate public.
 8. pg_restore the dump into Compose (keeping grants).
 9. Compare row counts (orders, order_items, products, customers, auth."user") and check
    has_table_privilege for both roles; exit 1 on any mismatch.
10. docker compose up -d --build api web (rebuilds the images), and print the dump path.
STEPS
    exit 0
fi

: "${COMMERCE_API_DB_PASSWORD:?Set COMMERCE_API_DB_PASSWORD in .env}"
: "${COMMERCE_AUTH_DB_PASSWORD:?Set COMMERCE_AUTH_DB_PASSWORD in .env}"
: "${COMMERCE_DB_PASSWORD:?Set COMMERCE_DB_PASSWORD in .env}"
: "${BETTER_AUTH_SECRET:?Set BETTER_AUTH_SECRET in .env}"

[[ -f compose.yaml && -f scripts/reseed_docker.sh ]] || { echo "Run from the repo root." >&2; exit 1; }
if [[ -z "$(docker compose ps --status running --quiet db 2>/dev/null)" ]]; then
    echo "The Compose db is not running. Start it: docker compose up -d --wait db" >&2
    exit 1
fi
echo "This REPLACES the Compose database with a freshly generated shop (seed 42, history to yesterday)."
read -r -p "Type 'replace' to continue: " answer
[[ "$answer" == "replace" ]] || { echo "Aborted." >&2; exit 1; }

cdb() { docker compose exec -T db psql -X -U commercelab -d commercelab -v ON_ERROR_STOP=1 "$@"; }
ndb() { psql -X -At -v ON_ERROR_STOP=1 "$NATIVE_DSN" "$@"; }

echo "== Roles in Compose"
cdb < commercelab/data/roles.sql
# Passwords travel on stdin inside the SQL text, never on argv.
q="'"
printf "ALTER ROLE commercelab_api PASSWORD '%s';\nALTER ROLE commercelab_auth PASSWORD '%s';\n" \
    "${COMMERCE_API_DB_PASSWORD//$q/$q$q}" "${COMMERCE_AUTH_DB_PASSWORD//$q/$q$q}" | cdb >/dev/null

echo "== Rebuilding the native database"
DATABASE_URL="$NATIVE_DSN" uv run python -m scripts.reset_db

echo "== Creating the admin '$ADMIN'"
DATABASE_URL="$NATIVE_AUTH_DSN" npm --prefix frontend run create-admin -- --username "$ADMIN"

echo "== Dumping to $DUMP"
(umask 077; pg_dump -Fc --dbname="$NATIVE_DSN" --file="$DUMP")

echo "== Replacing the Compose database"
docker compose stop web api
COMPOSE_BACKUP="${TMPDIR:-/tmp}/commercelab-compose-before-reseed-$(date +%s).dump"
echo "== Backing up the current Compose database to $COMPOSE_BACKUP"
(umask 077; docker compose exec -T db pg_dump -U commercelab -d commercelab -Fc > "$COMPOSE_BACKUP")
cdb -c 'DROP SCHEMA IF EXISTS auth CASCADE; DROP SCHEMA public CASCADE; CREATE SCHEMA public AUTHORIZATION commercelab;'
docker compose exec -T db pg_restore -U commercelab -d commercelab --single-transaction \
    --exit-on-error --no-owner --role=commercelab < "$DUMP"

echo "== Verifying"
COUNTS='SELECT (SELECT count(*) FROM orders), (SELECT count(*) FROM order_items),
  (SELECT count(*) FROM products), (SELECT count(*) FROM customers), (SELECT count(*) FROM auth."user")'
native_counts=$(ndb -c "$COUNTS")
compose_counts=$(cdb -At -c "$COUNTS")
if [[ "$native_counts" != "$compose_counts" ]]; then
    echo "Count mismatch. native: $native_counts  compose: $compose_counts" >&2
    exit 1
fi
auth_orders=$(cdb -At -c "SELECT has_table_privilege('commercelab_auth', 'orders', 'SELECT')")
api_orders=$(cdb -At -c "SELECT has_table_privilege('commercelab_api', 'orders', 'SELECT')")
if [[ "$auth_orders" != "f" || "$api_orders" != "t" ]]; then
    echo "Grant check failed: auth reads orders=$auth_orders (want f), api reads orders=$api_orders (want t)." >&2
    exit 1
fi
echo "Counts match ($compose_counts) and the grants are right."

docker compose up -d --build api web
echo "Done. New dump kept at $DUMP; the previous Compose database is at $COMPOSE_BACKUP"
