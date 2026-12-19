"""Send a realistic, signed Meta webhook to a running server (no Meta account needed).

Examples:
    python -m scripts.simulate_webhook --channel whatsapp --user 9779800000001 --text "2 momo"
    python -m scripts.simulate_webhook --channel messenger --user 1000001 --payload CAT:momo
    python -m scripts.simulate_webhook --channel instagram --user 2000001 --text hi
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from typing import Any

import httpx

from app.channels.base import sign_body
from app.config import Settings

PAGE_ID = "100000000000001"
IG_ID = "17841400000000001"
WABA_ID = "100000000000002"
PHONE_NUMBER_ID = "100000000000003"


def build_payload(channel: str, user: str, *, text: str | None = None,
                  payload: str | None = None, name: str = "Test Customer",
                  image: bool = False) -> dict[str, Any]:
    """A webhook body shaped like the ones Meta sends for one inbound message."""
    now = int(time.time())
    if channel == "whatsapp":
        msg: dict[str, Any] = {"from": user, "id": f"wamid.SIM{uuid.uuid4().hex}",
                               "timestamp": str(now)}
        if payload:
            msg.update(type="interactive", interactive={
                "type": "button_reply", "button_reply": {"id": payload, "title": payload[:20]}})
        elif image:
            msg.update(type="image", image={"id": "SIMMEDIA1", "mime_type": "image/jpeg"})
        else:
            msg.update(type="text", text={"body": text or "hi"})
        return {"object": "whatsapp_business_account", "entry": [{
            "id": WABA_ID, "changes": [{"field": "messages", "value": {
                "messaging_product": "whatsapp",
                "metadata": {"display_phone_number": "9779800000000",
                             "phone_number_id": PHONE_NUMBER_ID},
                "contacts": [{"profile": {"name": name}, "wa_id": user}],
                "messages": [msg]}}]}]}

    own = PAGE_ID if channel == "messenger" else IG_ID
    mid = f"m_SIM{uuid.uuid4().hex}"
    event: dict[str, Any] = {"sender": {"id": user}, "recipient": {"id": own},
                             "timestamp": now * 1000}
    if payload:
        event["message"] = {"mid": mid, "text": payload, "quick_reply": {"payload": payload}}
    elif image:
        event["message"] = {"mid": mid, "attachments": [
            {"type": "image", "payload": {"url": "https://example.com/screenshot.jpg"}}]}
    else:
        event["message"] = {"mid": mid, "text": text or "hi"}
    return {"object": "page" if channel == "messenger" else "instagram",
            "entry": [{"id": own, "time": now * 1000, "messaging": [event]}]}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--channel", choices=["whatsapp", "messenger", "instagram"],
                    default="whatsapp")
    ap.add_argument("--user", default="9779800000001", help="wa_id / PSID / IGSID")
    ap.add_argument("--text", default=None)
    ap.add_argument("--payload", default=None, help="button payload, e.g. CAT:momo")
    ap.add_argument("--image", action="store_true", help="send an image (payment screenshot)")
    ap.add_argument("--url", default=None, help="server base URL (default APP_HOST:APP_PORT)")
    ap.add_argument("--secret", default=None, help="app secret (default from .env)")
    ap.add_argument("--print", dest="print_only", action="store_true",
                    help="print the signed request instead of sending it")
    args = ap.parse_args(argv)

    settings = Settings()
    secret = args.secret
    if secret is None:
        secret = (settings.instagram_app_secret_resolved() if args.channel == "instagram"
                  else settings.meta_app_secret)
    if not secret:
        print("No app secret: set META_APP_SECRET in .env or pass --secret", file=sys.stderr)
        return 2
    body = json.dumps(build_payload(args.channel, args.user, text=args.text,
                                    payload=args.payload, image=args.image)).encode()
    headers = {"Content-Type": "application/json",
               "X-Hub-Signature-256": sign_body(secret, body)}
    base = args.url or f"http://{settings.app_host}:{settings.app_port}"
    url = f"{base.rstrip('/')}/webhooks/{args.channel}"
    if args.print_only:
        print(f"POST {url}\nX-Hub-Signature-256: {headers['X-Hub-Signature-256']}\n"
              f"{body.decode()}")
        return 0
    try:
        resp = httpx.post(url, content=body, headers=headers, timeout=10)
    except httpx.HTTPError as exc:
        print(f"Request failed: {exc}", file=sys.stderr)
        return 1
    print(f"{resp.status_code} {resp.text}")
    return 0 if resp.status_code == 200 else 1


if __name__ == "__main__":
    raise SystemExit(main())
