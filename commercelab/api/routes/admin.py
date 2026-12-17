"""Admin routes: the dashboard snapshot and its live activity stream. All need sign-in.

`Admin` comes first in each signature, so an unauthenticated request is refused
before it takes a pooled connection.
"""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from fastapi.responses import StreamingResponse

from commercelab.analytics.dashboard import (
    DashboardCache,
    dashboard_snapshot,
    insights_snapshot,
)
from commercelab.analytics.live import ActivityHub, activity_events
from commercelab.analytics.windows import Range
from commercelab.api.admin_auth import Admin
from commercelab.api.dependencies import Conn, Provider
from commercelab.api.models import (
    ERROR_OR_VALIDATION,
    AdminOrderOut,
    AdminRefundOut,
    AdminRequestOut,
    ApproveOrderRequest,
    CancelOrder,
    ConflictOut,
    DashboardOut,
    DecisionNote,
    ErrorOut,
    InsightsOut,
    RetryRefund,
)
from commercelab.domain import orders, payments, requests

router = APIRouter(prefix="/admin", tags=["admin"])

SIGN_IN_REQUIRED = {
    401: {"model": ErrorOut, "description": "No valid token"},
    403: {"model": ErrorOut, "description": "Admin access required"},
}
SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


def get_activity_hub(request: Request) -> ActivityHub:
    """The process's hub, made in the app's lifespan. Tests override this."""
    return request.app.state.activity


def get_dashboard_cache(request: Request) -> DashboardCache:
    """The process's snapshot cache, made in the app's lifespan. Tests override this."""
    return request.app.state.dashboard_cache


Hub = Annotated[ActivityHub, Depends(get_activity_hub)]
Cache = Annotated[DashboardCache, Depends(get_dashboard_cache)]


@router.get("/dashboard", responses={**SIGN_IN_REQUIRED, 422: ERROR_OR_VALIDATION})
def dashboard(
    _: Admin,
    conn: Conn,
    hub: Hub,
    cache: Cache,
    category: Annotated[str | None, Query(description="A category slug; absent for all.")] = None,
    range_: Annotated[Range, Query(alias="range")] = "30d",
) -> DashboardOut:
    """Every figure the dashboard shows, from one read. Refetch on each activity event."""
    return dashboard_snapshot(
        conn, cache, hub, category=category, range_=range_, now=datetime.now(UTC)
    )


@router.get("/insights", responses={**SIGN_IN_REQUIRED, 422: ERROR_OR_VALIDATION})
def insights(
    _: Admin,
    conn: Conn,
    hub: Hub,
    cache: Cache,
    response: Response,
    horizon: Annotated[Literal["14", "30"], Query(description="Forecast horizon in days (14 or 30).")] = "14",
) -> InsightsOut:
    """Demand forecast, lead-time supply-chain plan, RFM segments, and basket affinity."""
    response.headers["Cache-Control"] = "no-store"
    days: Literal[14, 30] = 30 if horizon == "30" else 14
    return insights_snapshot(conn, cache, hub, horizon_days=days, now=datetime.now(UTC))


@router.get(
    "/events",
    response_class=StreamingResponse,
    responses={
        200: {
            "description": "Server-sent events: `event: activity` with the data version, "
            "first at once and then on every change; `: ping` every 15 s. Ends when the "
            "token expires.",
            "content": {"text/event-stream": {"schema": {"type": "string"}}},
        },
        **SIGN_IN_REQUIRED,
    },
)
async def events(principal: Admin, hub: Hub) -> StreamingResponse:
    return StreamingResponse(
        activity_events(hub, until=principal.expires_at),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )


AFTERCARE_RESPONSES = {
    **SIGN_IN_REQUIRED,
    404: {"model": ErrorOut},
    409: {"model": ConflictOut},
    422: ERROR_OR_VALIDATION,
}
RecordId = Annotated[int, Path(gt=0, le=2**63 - 1)]


@router.get("/orders/{reference}", responses={**SIGN_IN_REQUIRED, 404: {"model": ErrorOut}})
def get_order(_: Admin, conn: Conn, reference: str, response: Response) -> AdminOrderOut:
    response.headers["Cache-Control"] = "no-store"
    return AdminOrderOut(**orders.get_admin_order(conn, reference))


@router.post("/orders/{reference}/fulfil", responses=AFTERCARE_RESPONSES)
def fulfil_order(principal: Admin, conn: Conn, reference: str) -> AdminOrderOut:
    orders.fulfil(conn, order_id=orders.order_id_by_reference(reference), admin_id=principal.user_id)
    return AdminOrderOut(**orders.get_admin_order(conn, reference))


@router.post("/orders/{reference}/cancel", responses=AFTERCARE_RESPONSES)
def cancel_order(
    principal: Admin, conn: Conn, provider: Provider, reference: str, body: CancelOrder,
) -> AdminRefundOut:
    refund = orders.cancel_paid(
        conn, provider, order_id=orders.order_id_by_reference(reference), admin_id=principal.user_id,
        note=body.note, expected_request_id=body.expected_request_id,
    )
    return AdminRefundOut(**payments.present_refund(refund))


@router.post("/requests/{request_id}/approve", responses=AFTERCARE_RESPONSES)
def approve_request(
    principal: Admin, conn: Conn, provider: Provider, request_id: RecordId, body: ApproveOrderRequest,
) -> AdminRefundOut:
    amount = Decimal(body.amount) if body.amount is not None else None
    refund = orders.approve_request(
        conn, provider, request_id=request_id, admin_id=principal.user_id, amount=amount, note=body.note,
    )
    return AdminRefundOut(**payments.present_refund(refund))


@router.post("/requests/{request_id}/decline", responses=AFTERCARE_RESPONSES)
def decline_request(
    principal: Admin, conn: Conn, request_id: RecordId, body: DecisionNote,
) -> AdminRequestOut:
    row = requests.decline(conn, request_id=request_id, admin_id=principal.user_id, note=body.note)
    return AdminRequestOut(**orders.present_request(row, requests.decision_time(conn)))


@router.post("/refunds/{refund_id}/retry", responses=AFTERCARE_RESPONSES)
def retry_refund(_: Admin, conn: Conn, provider: Provider, refund_id: RecordId, body: RetryRefund) -> AdminRefundOut:
    return AdminRefundOut(**payments.present_refund(payments.retry_refund(
        conn, provider, refund_id=refund_id, expected_attempt=body.expected_attempt,
    )))
