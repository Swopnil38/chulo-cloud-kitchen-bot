"""Friendly HTML error pages for people (kitchen screen and customer payment pages).

Browsers that ask for HTML on /kitchen or /pay get a styled page that says what happened and
what to do next. Everything else (webhooks, the bridge, API clients, tests asking for JSON)
keeps FastAPI's default JSON errors. Status codes and headers (WWW-Authenticate) are kept.
"""
from __future__ import annotations

from dataclasses import dataclass

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import PlainTextResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

HTML_PREFIXES = ("/kitchen", "/pay/")


@dataclass(frozen=True, slots=True)
class ErrorCopy:
    title: str
    message: str
    action_url: str | None = None
    action_text: str | None = None


STAFF_COPY = {
    401: ErrorCopy("Sign in to see the kitchen board",
                   "Reload the page and enter the kitchen username and password. The owner "
                   "set them in the .env file (KITCHEN_USERNAME and KITCHEN_PASSWORD).",
                   "/kitchen", "Sign in again"),
    403: ErrorCopy("That button press was blocked",
                   "Buttons only work from this kitchen screen, so a press from another page or "
                   "an old tab is refused. Go back to the board and press it again.",
                   "/kitchen", "Back to the board"),
    404: ErrorCopy("This order or page does not exist",
                   "The address may be mistyped, or the order number is wrong. "
                   "Every order of the day is on the board.",
                   "/kitchen", "Back to the board"),
    500: ErrorCopy("The board hit an error",
                   "Reload the page. If this keeps happening, run \"make doctor\" and check the "
                   "newest file in data/logs.",
                   "/kitchen", "Reload the board"),
}
CUSTOMER_COPY = {
    404: ErrorCopy("This link does not work",
                   "Please use the latest payment link from the chat."),
    500: ErrorCopy("This page did not load",
                   "Try the link again in a minute. Your money is safe: a payment is only "
                   "counted once it is confirmed, and the chat will tell you."),
}
GENERIC = ErrorCopy("Something went wrong", "Go back to the chat and try again.")


def wants_html(request: Request) -> bool:
    accept = request.headers.get("accept", "")
    return request.url.path.startswith(HTML_PREFIXES) and "text/html" in accept


def render_error(request: Request, status: int,
                 headers: dict[str, str] | None = None) -> Response:
    staff = request.url.path.startswith("/kitchen")
    table = STAFF_COPY if staff else CUSTOMER_COPY
    copy = table.get(status) or table.get(500 if status >= 500 else 404) or GENERIC
    container = getattr(request.app.state, "container", None)
    if container is None:  # very early failure: no templates to render with
        return PlainTextResponse(copy.title, status_code=status, headers=headers)
    out = {"Cache-Control": "no-store", **(headers or {})}
    return container.templates.TemplateResponse(request, "error.html", {
        "kitchen_name": container.settings.kitchen_name,
        "staff": staff,
        "status": status,
        "title": copy.title,
        "message": copy.message,
        "action_url": copy.action_url,
        "action_text": copy.action_text,
    }, status_code=status, headers=out)


async def html_http_exception(request: Request, exc: Exception) -> Response:
    assert isinstance(exc, StarletteHTTPException)
    if not wants_html(request):
        return await http_exception_handler(request, exc)
    return render_error(request, exc.status_code, getattr(exc, "headers", None))


async def html_server_error(request: Request, exc: Exception) -> Response:
    # the server still logs the traceback (Starlette re-raises after this handler)
    if not wants_html(request):
        return PlainTextResponse("Internal Server Error", status_code=500)
    return render_error(request, 500)


def install(app: FastAPI) -> None:
    app.add_exception_handler(StarletteHTTPException, html_http_exception)
    app.add_exception_handler(Exception, html_server_error)
