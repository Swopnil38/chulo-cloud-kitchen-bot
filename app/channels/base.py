"""Shared helpers and the abstract base class for Meta channel adapters."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, ClassVar

import httpx

from app.config import Settings
from app.contracts import Channel, IncomingMessage, Option, OutgoingMessage, SendResult

log = logging.getLogger(__name__)

GRAPH_FB = "https://graph.facebook.com"
GRAPH_IG = "https://graph.instagram.com"
ELLIPSIS = "…"
RETRY_STATUSES = frozenset({500, 502, 503, 504})


def verify_meta_signature(app_secret: str, raw_body: bytes, header: str | None) -> bool:
    """Check `X-Hub-Signature-256: sha256=<hex>` over the raw request body."""
    if not app_secret or not header:
        return False
    prefix, _, received = header.strip().partition("=")
    if prefix.lower() != "sha256" or not received:
        return False
    expected = hmac.new(app_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), received.strip().lower().encode())


def sign_body(app_secret: str, raw_body: bytes) -> str:
    """Header value Meta would send for `raw_body` (used by tests and the simulator)."""
    digest = hmac.new(app_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def truncate(text: str, limit: int) -> str:
    """Cut to at most `limit` characters, ending with an ellipsis when cut."""
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + ELLIPSIS


def truncate_utf8(text: str, max_bytes: int) -> str:
    """Cut to at most `max_bytes` UTF-8 bytes without splitting a character."""
    if len(text.encode("utf-8")) <= max_bytes:
        return text
    budget = max_bytes - len(ELLIPSIS.encode("utf-8"))
    if budget <= 0:
        return ""
    out: list[str] = []
    used = 0
    for ch in text:
        size = len(ch.encode("utf-8"))
        if used + size > budget:
            break
        out.append(ch)
        used += size
    return "".join(out).rstrip() + ELLIPSIS


_BOLD = re.compile(r"\*(?=[^\s*])([^*\n]*?[^\s*])\*|\*([^\s*])\*")


def strip_bold(text: str) -> str:
    """Remove WhatsApp-style *bold* markers (Messenger/Instagram show them literally)."""
    return _BOLD.sub(lambda m: m.group(1) or m.group(2), text)


def numbered_lines(options: list[Option]) -> str:
    """'1. Title - description' per option (fallback when buttons cannot show details)."""
    rows = []
    for i, opt in enumerate(options, start=1):
        row = f"{i}. {opt.title}"
        if opt.description:
            row += f" - {opt.description}"
        rows.append(row)
    return "\n".join(rows)


def compose_text(msg: OutgoingMessage, *, with_numbered: bool) -> str:
    """Header, text, optional numbered option lines and footer as one plain text body."""
    parts = [p for p in (msg.header, msg.text) if p]
    if with_numbered and msg.options:
        parts.append(numbered_lines(msg.options))
    if msg.footer:
        parts.append(msg.footer)
    return "\n\n".join(parts)


@dataclass(frozen=True, slots=True)
class CallResult:
    """Outcome of one Graph API call."""
    kind: str
    ok: bool
    status_code: int | None = None
    error: str | None = None


def _error_text(resp: httpx.Response) -> str:
    try:
        data = resp.json()
    except ValueError:
        return f"HTTP {resp.status_code}: {resp.text[:200]}"
    err = data.get("error") if isinstance(data, dict) else None
    if isinstance(err, dict):
        code = err.get("code")
        sub = err.get("error_subcode")
        message = str(err.get("message", ""))[:200]
        extra = f"/{sub}" if sub else ""
        return f"HTTP {resp.status_code} code {code}{extra}: {message}"
    return f"HTTP {resp.status_code}: {str(data)[:200]}"


class ChannelAdapter(ABC):
    """One Meta channel: parse webhooks, render and send messages."""

    channel: ClassVar[Channel]
    retry_delay: ClassVar[float] = 1.0
    meta_webhook: ClassVar[bool] = True   # False: inbound arrives another way (web bridge)

    def __init__(self, settings: Settings, http: httpx.AsyncClient) -> None:
        self.settings = settings
        self.http = http

    # ---------------------------------------------------------------- abstract
    @property
    @abstractmethod
    def enabled(self) -> bool: ...

    @abstractmethod
    def app_secret(self) -> str: ...

    @abstractmethod
    def parse(self, payload: dict[str, Any]) -> list[IncomingMessage]: ...

    @abstractmethod
    def render(self, user_id: str, msg: OutgoingMessage) -> list[dict[str, Any]]: ...

    @abstractmethod
    def endpoint(self) -> str: ...

    @abstractmethod
    def auth_headers(self) -> dict[str, str]: ...

    def endpoint_for(self, body: dict[str, Any]) -> str:
        """URL for one rendered body; Meta adapters post every body to one endpoint."""
        return self.endpoint()

    # ---------------------------------------------------------------- helpers
    @property
    def graph_version(self) -> str:
        v = self.settings.meta_graph_version.strip() or "v26.0"
        return v if v.startswith("v") else f"v{v}"

    def public_url(self, path: str) -> str:
        if path.startswith(("http://", "https://")):
            return path
        base = self.settings.public_base_url.rstrip("/")
        return f"{base}/{path.lstrip('/')}"

    @staticmethod
    def body_kind(body: dict[str, Any]) -> str:
        """Short kind for the outbound log: text, buttons, list, url, image."""
        if body.get("type") == "image":
            return "image"
        interactive = body.get("interactive")
        if isinstance(interactive, dict):
            return {"button": "buttons", "list": "list", "cta_url": "url"}.get(
                str(interactive.get("type")), "interactive")
        message = body.get("message")
        if isinstance(message, dict):
            att = message.get("attachment")
            if isinstance(att, dict):
                return "image" if att.get("type") == "image" else "url"
            if message.get("quick_replies"):
                return "buttons"
        return "text"

    async def post(self, body: dict[str, Any], *, kind: str | None = None) -> CallResult:
        """POST one body; retry once on 5xx / timeout / network error. Never raises."""
        kind = kind or self.body_kind(body)
        url = self.endpoint_for(body)
        last_error = "not sent"
        status: int | None = None
        for attempt in range(2):
            try:
                resp = await self.http.post(url, json=body, headers=self.auth_headers())
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = f"{type(exc).__name__}: {exc}"[:200]
                status = None
            except Exception as exc:  # defensive: never raise to the caller
                log.exception("%s send crashed", self.channel)
                return CallResult(kind, False, None, f"{type(exc).__name__}: {exc}"[:200])
            else:
                status = resp.status_code
                if 200 <= status < 300:
                    return CallResult(kind, True, status)
                last_error = _error_text(resp)
                if status not in RETRY_STATUSES:
                    break
            if attempt == 0:
                await asyncio.sleep(self.retry_delay)
        log.warning("%s send failed (%s): %s", self.channel, kind, last_error)
        return CallResult(kind, False, status, last_error)

    async def send_detailed(self, user_id: str, msg: OutgoingMessage) -> list[CallResult]:
        """Render and post every body in order; stop at the first failure."""
        try:
            bodies = self.render(user_id, msg)
        except Exception as exc:
            log.exception("%s render failed", self.channel)
            return [CallResult("text", False, None, f"render failed: {exc}"[:200])]
        results: list[CallResult] = []
        for body in bodies:
            res = await self.post(body)
            results.append(res)
            if not res.ok:
                break
        return results

    async def send(self, user_id: str, msg: OutgoingMessage) -> SendResult:
        results = await self.send_detailed(user_id, msg)
        if not results:
            return SendResult(ok=True, api_calls=0)
        failed = next((r for r in results if not r.ok), None)
        return SendResult(
            ok=failed is None,
            status_code=(failed or results[-1]).status_code,
            error=failed.error if failed else None,
            api_calls=len(results),
        )

    async def mark_read(self, msg: IncomingMessage) -> None:
        return None
