"""Domain exceptions -> HTTP responses, in one place for the whole API.

Domain modules raise their own exceptions and know nothing about HTTP; this
module decides what each one means to a client:
  404  the thing in the URL doesn't exist
  409  the request conflicts with the current state (stock, an earlier request)
  422  the body or query refers to something invalid
"""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from commercelab.analytics.dashboard import UnknownCategory
from commercelab.api.models import ConflictOut, InsufficientStockOut
from commercelab.domain import catalogue, images, inventory, orders, requests

STATUS_FOR = {
    catalogue.ProductNotFound: 404,
    catalogue.CollectionNotFound: 404,
    images.ImageNotFound: 404,
    orders.OrderNotFound: 404,
    orders.IdempotencyConflict: 409,
    orders.ProductUnavailable: 422,
    orders.CustomerNotFound: 422,
    UnknownCategory: 422,
    requests.NotFound: 404,
    requests.Invalid: 422,
}


def _as_json_error(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(status_code=STATUS_FOR[type(exc)], content={"detail": str(exc)})


def _insufficient_stock(request: Request, exc: inventory.InsufficientStock) -> JSONResponse:
    # Structured, so the storefront can say "only 2 left" without parsing text.
    body = InsufficientStockOut(
        detail=str(exc),
        product_id=exc.product_id,
        requested=exc.requested,
        available=exc.available,
    )
    return JSONResponse(status_code=409, content=body.model_dump())


def _aftercare_conflict(request: Request, exc: requests.Conflict) -> JSONResponse:
    return JSONResponse(status_code=409, content=ConflictOut(code=exc.code, detail=str(exc)).model_dump())


def register(app: FastAPI) -> None:
    for exception_type in STATUS_FOR:
        app.add_exception_handler(exception_type, _as_json_error)
    app.add_exception_handler(inventory.InsufficientStock, _insufficient_stock)
    app.add_exception_handler(requests.Conflict, _aftercare_conflict)
