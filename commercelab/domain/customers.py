"""Customers: who is checking out, and where the order goes.

There are no accounts. A guest checkout names a customer by email, and the
same email (in any letter case) is always the same customer; the schema's
unique index on lower(email) enforces it.

The delivery address is not stored on the customer: it is copied onto each
order (order_addresses), so an order keeps the address it was placed with.
"""

from dataclasses import dataclass

import psycopg


@dataclass(frozen=True)
class Contact:
    """The shopper's contact details, as typed at checkout."""

    email: str
    name: str
    phone: str


@dataclass(frozen=True)
class DeliveryAddress:
    """One order's delivery address. UK only in v1.

    name and phone are the recipient's: the checkout form takes them from the
    contact details.
    """

    name: str
    phone: str
    line1: str
    city: str
    postcode: str
    line2: str | None = None
    company: str | None = None
    vat_number: str | None = None
    country: str = "GB"


def find_or_create(
    conn: psycopg.Connection, contact: Contact, *, auth_user_id: str | None = None
) -> int:
    """The id of the customer row for this guest email or signed-in account.

    When auth_user_id is None (guest checkout), deduplicates case-insensitively on
    lower(email) among guest rows and never overwrites an existing guest's name or
    phone. When auth_user_id is set, creates or updates the isolated account row
    keyed by auth_user_id (so guest orders with the same email stay separate).

    Safe under concurrency via INSERT ... ON CONFLICT against the partial unique
    indexes on customers.
    """
    with conn.transaction():
        if auth_user_id is not None:
            row = conn.execute(
                "INSERT INTO customers (name, email, phone, auth_user_id) VALUES (%s, %s, %s, %s) "
                "ON CONFLICT (auth_user_id) WHERE auth_user_id IS NOT NULL "
                "DO UPDATE SET name = EXCLUDED.name, email = EXCLUDED.email, phone = EXCLUDED.phone "
                "RETURNING id",
                [contact.name, contact.email, contact.phone, auth_user_id],
            ).fetchone()
            return row[0]
        created = conn.execute(
            "INSERT INTO customers (name, email, phone) VALUES (%s, %s, %s) "
            "ON CONFLICT ((lower(email))) WHERE auth_user_id IS NULL DO NOTHING RETURNING id",
            [contact.name, contact.email, contact.phone],
        ).fetchone()
        if created is not None:
            return created[0]
        return conn.execute(
            "SELECT id FROM customers WHERE lower(email) = lower(%s) AND auth_user_id IS NULL",
            [contact.email],
        ).fetchone()[0]
