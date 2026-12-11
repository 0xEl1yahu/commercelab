"""Resolve orders left pending: unknown payments and expired stock holds.

Run from the repo root:

    uv run python -m scripts.reconcile --dry-run   # list what it would look at
    uv run python -m scripts.reconcile             # settle them

Safe to run as often as you like (by hand, or from cron every few minutes):
each order is settled at most once, and an order the provider can't answer
for is left alone until the next run. See orders.reconcile for the rules.

Demo only. PostgreSQL stores simulated charge receipts across processes.
Already-authorized refunds resume with the same attempt key.
"""

import argparse
import sys
from collections import Counter

from commercelab.api.dependencies import build_demo_provider
from commercelab.config import settings
from commercelab.data import db
from commercelab.domain import orders, payments


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="list candidates, change nothing")
    args = parser.parse_args(argv)

    if settings.app_env != "demo":
        sys.exit("Refusing to reconcile: no live payment provider is configured.")

    with db.connect() as conn:
        if args.dry_run:
            candidates = orders.reconcile_candidates(conn)
            for c in candidates:
                reason = "late charge" if c.payment_status == "failed" else (
                    "hold expired" if c.hold_expired else "payment unknown"
                )
                print(f"order {c.order_id}: payment {c.payment_id} {c.payment_status}, {reason}")
            print(f"{len(candidates)} order(s) would be checked")
            refunds = payments.refund_candidates(conn)
            for refund in refunds:
                print(f"refund {refund['id']}: attempt {refund['attempt_no']} {refund['status']}")
            print(f"{len(refunds)} refund(s) would be resumed")
            return

        provider = build_demo_provider(conn)
        refunds = payments.reconcile_refunds(conn, provider)
        results = orders.reconcile(conn, provider)

    summary = Counter(results.values())
    print(
        f"Checked {len(results)} order(s): {summary['paid']} paid, "
        f"{summary['cancelled']} cancelled, {summary['unchanged']} unchanged, "
        f"{summary['late_refund']} late charge refund(s)"
    )
    states = Counter(refunds.values())
    print(
        f"Resumed {len(refunds)} refund(s): {states['succeeded']} succeeded, "
        f"{states['failed']} failed, {states['unknown']} unknown"
    )


if __name__ == "__main__":
    main()
