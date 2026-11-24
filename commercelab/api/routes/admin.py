"""Admin routes: the dashboard snapshot and its live activity stream. All need sign-in.

`Admin` comes first in each signature, so an unauthenticated request is refused
before it takes a pooled connection.
"""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse

from commercelab.analytics.dashboard import DashboardCache, dashboard_snapshot
from commercelab.analytics.live import ActivityHub, activity_events
from commercelab.analytics.windows import Range
from commercelab.api.admin_auth import Admin
from commercelab.api.dependencies import Conn
from commercelab.api.models import ERROR_OR_VALIDATION, DashboardOut, ErrorOut

router = APIRouter(prefix="/admin", tags=["admin"])

SIGN_IN_REQUIRED = {401: {"model": ErrorOut, "description": "No valid admin token"}}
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
