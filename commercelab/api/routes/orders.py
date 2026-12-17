from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Path, Query, Response

from commercelab.api.admin_auth import Authenticated, OptionalAuth
from commercelab.api.dependencies import Conn, Provider
from commercelab.api.models import (
    ERROR_OR_VALIDATION,
    AccountOrdersOut,
    CheckoutOut,
    CheckoutRequest,
    ConflictOut,
    CreateOrderRequest,
    CustomerOrderOut,
    CustomerRequestOut,
    ErrorOut,
    InsufficientStockOut,
)
from commercelab.domain import orders, requests
from commercelab.domain.customers import Contact, DeliveryAddress

router = APIRouter(tags=["orders"])


@router.post(
    "/checkout",
    status_code=201,
    responses={
        200: {"model": CheckoutOut, "description": "A retry: the original order, unchanged"},
        401: {"model": ErrorOut, "description": "Invalid or malformed Authorization header"},
        409: {
            # InsufficientStockOut for stock; ErrorOut for a reused Idempotency-Key.
            "model": InsufficientStockOut | ErrorOut,
            "description": "Not enough stock (with the numbers), or the key was used for "
            "a different request",
        },
        422: ERROR_OR_VALIDATION,
    },
)
def checkout(
    principal: OptionalAuth,
    conn: Conn,
    provider: Provider,
    body: CheckoutRequest,
    response: Response,
    idempotency_key: Annotated[str, Header(min_length=1, max_length=255)],
) -> CheckoutOut:
    """Place and pay for an order as a guest or signed-in account.

    Send the same Idempotency-Key header when retrying (a timeout, a double
    click): the original order comes back with 200 and the customer is never
    charged twice. 201 means this request created the order. The order's
    payment outcome distinguishes a decline, pending confirmation, and later
    cancellation. Retry a pending checkout with the same key.
    """
    contact = Contact(email=body.contact.email, name=body.contact.name, phone=body.contact.phone)
    # The recipient is the person checking out: the form has one name and phone.
    address = DeliveryAddress(
        name=body.contact.name,
        phone=body.contact.phone,
        line1=body.address.line1,
        line2=body.address.line2,
        city=body.address.city,
        postcode=body.address.postcode,
        company=body.address.company,
        vat_number=body.address.vat_number,
        country=body.address.country,
    )
    result = orders.guest_checkout(
        conn,
        provider,
        contact=contact,
        address=address,
        items=[(item.product_id, item.quantity) for item in body.items],
        idempotency_key=idempotency_key,
        auth_user_id=principal.user_id if principal is not None else None,
    )
    if not result.created:
        response.status_code = 200
    response.headers["Cache-Control"] = "no-store"
    return CheckoutOut(**result.order)


@router.get(
    "/me/orders",
    responses={
        401: {"model": ErrorOut, "description": "Sign in required"},
        422: ERROR_OR_VALIDATION,
    },
)
def list_my_orders(
    principal: Authenticated,
    conn: Conn,
    response: Response,
    limit: Annotated[int, Query(ge=0, le=50)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AccountOrdersOut:
    """Signed-in account's order history and saved phone number (limit=0 for prefill only)."""
    response.headers["Cache-Control"] = "no-store"
    return AccountOrdersOut(
        **orders.list_account_orders(
            conn, auth_user_id=principal.user_id, limit=limit, offset=offset
        )
    )


@router.get("/orders/{token}", responses={404: {"model": ErrorOut}})
def get_order(conn: Conn, token: str, response: Response) -> CustomerOrderOut:
    """An order by its unguessable token. There is no route by numeric id."""
    response.headers["Cache-Control"] = "no-store"
    return CustomerOrderOut(**orders.get_customer_order(conn, token))


AFTERCARE_RESPONSES = {
    404: {"model": ErrorOut},
    409: {"model": ConflictOut},
    422: ERROR_OR_VALIDATION,
}


@router.post("/orders/{token}/requests", status_code=201, responses={
    200: {"model": CustomerRequestOut}, **AFTERCARE_RESPONSES,
})
def create_request(
    conn: Conn, token: str, body: CreateOrderRequest, response: Response,
    idempotency_key: Annotated[UUID, Header()],
) -> CustomerRequestOut:
    row, created = requests.create(
        conn, token=token, client_key=idempotency_key, kind=body.kind, reason=body.reason,
    )
    response.headers["Cache-Control"] = "no-store"
    if not created:
        response.status_code = 200
    return CustomerRequestOut(**orders.present_saved_request(conn, row))


@router.post("/orders/{token}/requests/{request_id}/withdraw", responses=AFTERCARE_RESPONSES)
def withdraw_request(
    conn: Conn, token: str, request_id: Annotated[int, Path(gt=0, le=2**63 - 1)], response: Response,
) -> CustomerRequestOut:
    row = requests.withdraw(conn, token=token, request_id=request_id)
    response.headers["Cache-Control"] = "no-store"
    return CustomerRequestOut(**orders.present_request(row, requests.decision_time(conn)))
