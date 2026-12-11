"""What routes receive: a database connection and a payment provider.

A route declares a parameter of type Conn or Provider and FastAPI supplies it.
Tests replace these with `app.dependency_overrides`.
"""

from typing import Annotated

import psycopg
from fastapi import Depends, HTTPException

from commercelab.config import settings
from commercelab.data import db
from commercelab.domain import payments


def build_demo_provider(conn: psycopg.Connection) -> payments.SimulatedProvider:
    """The simulated provider, declining settings.simulated_decline_percent% of payments."""
    return payments.SimulatedProvider(conn=conn, decline_percent=settings.simulated_decline_percent)


# Both the provider and route use the same idle autocommit connection.
Conn = Annotated[psycopg.Connection, Depends(db.get_conn)]


def get_payment_provider(conn: Conn) -> payments.PaymentProvider:
    """The payment provider for this environment.

    Principle 9 (demo/live separation): the simulated provider only exists in
    demo. There is no live provider yet, so live checkout refuses to run.
    """
    if settings.app_env != "demo":
        raise HTTPException(status_code=503, detail="No live payment provider is configured")
    return build_demo_provider(conn)


Provider = Annotated[payments.PaymentProvider, Depends(get_payment_provider)]
