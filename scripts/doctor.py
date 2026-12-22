"""Check that this computer is ready to run Chulo and print a PASS/WARN/FAIL table.

    python -m scripts.doctor [--offline] [--env .env]

Checks: Python version, .env, configuration, menu, database, Excel folder, printer, AI model
(Ollama), payments, Meta tokens for each enabled channel, the WhatsApp web bridge (when
WHATSAPP_PROVIDER=web_bridge), public URL / Cloudflare tunnel.
Exit code 1 when any check FAILs (WARN does not fail).
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO
from urllib.parse import urlparse

import httpx

ROOT = Path(__file__).resolve().parent.parent

PASS, WARN, FAIL, SKIP = "PASS", "WARN", "FAIL", "SKIP"


@dataclass(frozen=True, slots=True)
class Check:
    name: str
    status: str
    detail: str
    fix: str = ""


# ---------------------------------------------------------------- individual checks

def check_python(version: tuple[int, int] | None = None) -> Check:
    v = version or (sys.version_info.major, sys.version_info.minor)
    text = f"{v[0]}.{v[1]}"
    if v < (3, 11):
        return Check("Python", FAIL, f"Python {text} is too old", "Install Python 3.11 or newer")
    return Check("Python", PASS, f"Python {text}")


def check_env_file(env_path: Path) -> Check:
    if env_path.exists():
        return Check(".env file", PASS, str(env_path.name))
    return Check(".env file", WARN, "no .env (using defaults)",
                 "Run scripts/setup.sh (or copy .env.example to .env)")


def check_secrets(settings) -> list[Check]:
    out: list[Check] = []
    prod = settings.app_env == "prod"
    bad = FAIL if prod else WARN
    out.append(Check("APP_SECRET_KEY", PASS, "set") if settings.app_secret_key else
               Check("APP_SECRET_KEY", bad, "empty (pay links use a dev key)",
                     "Run scripts/setup.sh or set APP_SECRET_KEY in .env"))
    out.append(Check("Kitchen password", PASS, "set") if settings.kitchen_password else
               Check("Kitchen password", WARN, "empty: a new random one is logged at each start",
                     "Set KITCHEN_PASSWORD in .env"))
    if prod:
        problems = settings.validate_for_prod()
        if problems:
            out.append(Check("Production config", FAIL, "; ".join(problems),
                             "Fill in .env (see docs/OWNER_CHECKLIST.md)"))
        else:
            out.append(Check("Production config", PASS, "all required values present"))
    return out


def check_meta_channels(settings) -> list[Check]:
    """One row per channel: SKIP when disabled, FAIL when enabled with missing values."""
    rows: list[Check] = []
    whatsapp_cloud = settings.whatsapp_enabled and not settings.whatsapp_web_bridge
    enabled_any = settings.messenger_enabled or settings.instagram_enabled or whatsapp_cloud
    if enabled_any:
        rows.append(Check("META_VERIFY_TOKEN", PASS, "set") if settings.meta_verify_token else
                    Check("META_VERIFY_TOKEN", FAIL, "empty: Meta cannot verify the webhook",
                          "Set META_VERIFY_TOKEN in .env"))
    channels: list[tuple[str, bool, list[tuple[str, str]]]] = [
        ("Messenger", settings.messenger_enabled, [
            ("MESSENGER_PAGE_ACCESS_TOKEN", settings.messenger_page_access_token),
            ("META_APP_SECRET", settings.meta_app_secret)]),
        ("Instagram", settings.instagram_enabled, [
            ("INSTAGRAM_ACCESS_TOKEN", settings.instagram_access_token),
            ("INSTAGRAM_APP_SECRET or META_APP_SECRET",
             settings.instagram_app_secret_resolved())]),
        ("WhatsApp", settings.whatsapp_enabled, [
            ("WHATSAPP_ACCESS_TOKEN", settings.whatsapp_access_token),
            ("WHATSAPP_PHONE_NUMBER_ID", settings.whatsapp_phone_number_id),
            ("META_APP_SECRET", settings.meta_app_secret)]),
    ]
    for name, enabled, needs in channels:
        label = f"Meta: {name}"
        if name == "WhatsApp" and settings.whatsapp_web_bridge:
            rows.append(Check(label, SKIP, "WHATSAPP_PROVIDER=web_bridge (see the bridge rows)"))
            continue
        if not enabled:
            rows.append(Check(label, SKIP, "disabled"))
            continue
        missing = [key for key, value in needs if not value]
        if missing:
            rows.append(Check(label, FAIL, "missing " + ", ".join(missing),
                              "See docs/META_SETUP.md"))
        else:
            rows.append(Check(label, PASS, "enabled, tokens present"))
    return rows


BRIDGE_DIR = ROOT / "bridge" / "whatsapp-web"
BRIDGE_DOC = "docs/WHATSAPP_WEB_BRIDGE.md"


def node_major(which: Callable[[str], str | None] = shutil.which) -> int | None:
    """Major version of the `node` on PATH, or None when it is missing or broken."""
    node = which("node")
    if not node:
        return None
    try:
        res = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=5,
                             check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.match(r"v(\d+)\.", res.stdout.strip())
    return int(m.group(1)) if m else None


def check_whatsapp_bridge(settings, http: httpx.Client | None, offline: bool, *,
                          node_version: Callable[[], int | None] = node_major,
                          bridge_dir: Path = BRIDGE_DIR) -> list[Check]:
    """Rows for WHATSAPP_PROVIDER=web_bridge: token, Node.js, packages, link status."""
    if not settings.whatsapp_web_bridge:
        return []
    rows: list[Check] = [Check("WhatsApp bridge", WARN,
                               "UNOFFICIAL linked-device mode: the number may be banned",
                               f"Use a spare number, keep volume low ({BRIDGE_DOC})")]
    if not settings.whatsapp_enabled:
        rows.append(Check("WhatsApp", FAIL, "WHATSAPP_PROVIDER=web_bridge but "
                          "WHATSAPP_ENABLED=false", "Set WHATSAPP_ENABLED=true in .env"))
    rows.append(Check("BRIDGE_TOKEN", PASS, "set") if settings.bridge_token else
                Check("BRIDGE_TOKEN", FAIL, "empty: the bridge cannot talk to the app",
                      "Run scripts/setup.sh (or set BRIDGE_TOKEN to long random text)"))
    major = node_version()
    if major is None:
        rows.append(Check("Node.js", FAIL, "node not found",
                          f"Install Node.js 20 or newer ({BRIDGE_DOC})"))
    elif major < 20:
        rows.append(Check("Node.js", FAIL, f"Node.js {major} is too old",
                          f"Install Node.js 20 or newer ({BRIDGE_DOC})"))
    else:
        rows.append(Check("Node.js", PASS, f"Node.js {major}"))
    if (bridge_dir / "node_modules" / "@whiskeysockets" / "baileys").is_dir():
        rows.append(Check("Bridge packages", PASS, "installed"))
    else:
        rows.append(Check("Bridge packages", FAIL, "not installed", "Run: make bridge-install"))
    base = settings.bridge_url.rstrip("/")
    if offline or http is None:
        rows.append(Check("Bridge link", SKIP, f"{base}: not checked (--offline)"))
        return rows
    try:
        resp = http.get(f"{base}/health", timeout=3)
        data = resp.json() if resp.status_code == 200 else {}
    except Exception as exc:
        rows.append(Check("Bridge link", WARN, f"bridge not running at {base} "
                          f"({exc.__class__.__name__})", "Start it: make bridge"))
        return rows
    if data.get("connected"):
        rows.append(Check("Bridge link", PASS, f"linked as {data.get('me') or '?'}"))
    else:
        rows.append(Check("Bridge link", WARN, "bridge running but WhatsApp is not linked",
                          f"Scan the QR: open {base}/qr (make bridge-qr)"))
    return rows


def check_menu(settings) -> list[Check]:
    from app.core.menu import Menu, MenuError

    rows: list[Check] = []
    try:
        menu = Menu.load(settings.menu_file)
        n = len(menu.all_items())
        rows.append(Check("Menu", PASS, f"{settings.menu_file}: {n} items"))
    except (MenuError, OSError) as exc:
        rows.append(Check("Menu", FAIL, f"{settings.menu_file}: {exc}",
                          "Fix data/menu.yaml (python -m scripts.seed --check-menu)"))
    from app.core.messages import Messages, MessagesError

    try:
        wording = Messages.load(settings.messages_file)
        rows.append(Check("Messages", PASS,
                          f"{settings.messages_file}: {len(wording.texts)} texts"))
    except MessagesError as exc:
        rows.append(Check("Messages", FAIL, str(exc)[:300],
                          "Fix data/messages.yaml (python -m scripts.seed --check-messages)"))
    if Path(settings.faq_file).exists():
        rows.append(Check("FAQ", PASS, settings.faq_file))
    else:
        rows.append(Check("FAQ", WARN, f"{settings.faq_file} not found",
                          "Create data/faq.md with opening hours, delivery areas, ..."))
    return rows


def check_liquor(settings) -> Check:
    from app.core.liquor import bad_dry_days, liquor_state
    from app.core.menu import Menu, MenuError

    try:
        menu = Menu.load(settings.menu_file)
    except (MenuError, OSError):
        return Check("Liquor", SKIP, "menu not readable")
    if not menu.has_liquor():
        return Check("Liquor", SKIP, "no liquor categories in the menu")
    if not settings.liquor_enabled:
        return Check("Liquor", PASS, "LIQUOR_ENABLED=false: bottles hidden on the website and chat")
    bad = bad_dry_days(settings)
    if bad:
        return Check("Liquor", WARN, f"LIQUOR_DRY_DAYS has entries that are not dates: "
                     f"{', '.join(bad)[:120]}", "Write dry days as YYYY-MM-DD, comma separated")
    state = liquor_state(clock_now(), settings)
    raw = Path(settings.menu_file).read_text(encoding="utf-8")
    if "SAMPLE DATA" in raw:
        return Check("Liquor", WARN, "the liquor list and prices in the menu are still samples",
                     "Put your own licensed stock and prices in data/menu.yaml "
                     "(see docs/WEB_STORE.md), then remove the SAMPLE DATA comment")
    return Check("Liquor", PASS, f"on sale {state.hours}, {settings.liquor_min_age}+ with ID "
                 "(your excise licence is required)")


def check_offers(settings) -> Check:
    from app.core.menu import Menu, MenuError
    from app.core.offers import load_offers

    if not settings.offers_file:
        return Check("Offers", SKIP, "OFFERS_FILE is empty: no offers on the website")
    if not Path(settings.offers_file).exists():
        return Check("Offers", SKIP, f"{settings.offers_file} not found: no offers")
    try:
        menu = Menu.load(settings.menu_file)
    except (MenuError, OSError):
        menu = None
    offers, problems = load_offers(settings.offers_file, menu)
    if problems:
        return Check("Offers", WARN, f"{len(problems)} offer(s) skipped: {problems[0][:120]}",
                     "Fix data/offers.yaml (see docs/WEB_STORE.md), then Reload menu")
    raw = Path(settings.offers_file).read_text(encoding="utf-8")
    if "SAMPLE OFFERS" in raw and offers:
        return Check("Offers", WARN, f"{len(offers)} sample offers are live on the website",
                     "Change or delete them in data/offers.yaml, then remove the SAMPLE OFFERS "
                     "line")
    return Check("Offers", PASS, f"{len(offers)} offer(s)")


def check_login(settings) -> Check:
    if settings.otp_mode == "sms":
        return Check("Customer login", WARN, "OTP_MODE=sms but no SMS provider is built in yet: "
                     "login codes cannot be sent", "Set OTP_MODE=test, or add an SMS provider "
                     "(docs/WEB_STORE.md, Real SMS codes later)")
    allowed = settings.test_login_phone_set
    if not allowed:
        note = "test mode with TEST_LOGIN_PHONES empty: customer login is off (guests order)"
        status = WARN if settings.app_env == "prod" else PASS
        return Check("Customer login", status, note,
                     "Add your own test numbers to TEST_LOGIN_PHONES to try the login, or switch "
                     "on real SMS codes" if status == WARN else "")
    n = len(allowed)
    return Check("Customer login", PASS,
                 f"test mode: only {n} test number{'s' if n != 1 else ''} in TEST_LOGIN_PHONES "
                 "can log in, no SMS")


def clock_now():
    from app.core.clock import utcnow

    return utcnow()


def check_database(settings) -> list[Check]:
    from sqlalchemy import func, select, text

    from app.db.base import init_db, make_engine, make_session_factory
    from app.db.models import Customer
    from scripts.chat_cli import DEFAULT_USERS
    from scripts.seed import DEMO_CUSTOMERS

    demo_ids = {c[1] for c in DEMO_CUSTOMERS} | set(DEFAULT_USERS.values())

    try:
        engine = make_engine(settings.database_url)
        try:
            init_db(engine)
            with engine.begin() as conn:
                conn.execute(text("CREATE TABLE IF NOT EXISTS _doctor (x INTEGER)"))
                conn.execute(text("DROP TABLE _doctor"))
            factory = make_session_factory(engine)
            with factory() as db:
                demo = db.scalar(select(func.count()).select_from(Customer).where(
                    Customer.channel_user_id.in_(demo_ids)))
        finally:
            engine.dispose()
    except Exception as exc:  # any driver/filesystem error is a failed check
        return [Check("Database", FAIL, f"{settings.database_url}: {exc.__class__.__name__}: "
                      f"{str(exc)[:120]}", "Check DATABASE_URL and folder permissions")]
    rows = [Check("Database", PASS, f"{settings.database_url} (writable)")]
    if demo:
        status = FAIL if settings.app_env == "prod" else WARN
        rows.append(Check("Demo data", status, f"{demo} demo customers in the database",
                          "Before going live run: make reset-db"))
    return rows


def check_dir_writable(label: str, directory: str) -> Check:
    path = Path(directory)
    try:
        path.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path, prefix=".doctor-", delete=True):
            pass
    except OSError as exc:
        return Check(label, FAIL, f"{directory} not writable ({exc.__class__.__name__})",
                     "Fix permissions or change the path in .env")
    return Check(label, PASS, f"{directory} (writable)")


def check_printer(settings) -> Check:
    from app.kitchen.printer import build_printer

    backend = settings.printer_backend
    try:
        result = build_printer(settings).check()
    except Exception as exc:
        return Check("Printer", FAIL, f"{backend}: {exc}", "See docs/PAYMENTS_PRINTING_SETUP.md")
    if backend == "none":
        return Check("Printer", WARN, "printing disabled (PRINTER_BACKEND=none)",
                     "Set PRINTER_BACKEND (see docs/PAYMENTS_PRINTING_SETUP.md)")
    if result.startswith("ok"):
        extra = " (tickets saved as files only)" if backend == "file" else ""
        return Check("Printer", PASS, f"{backend}: {result}{extra}")
    return Check("Printer", WARN, f"{backend}: {result}",
                 "Check the printer, then: make print-test")


def check_llm(settings, http: httpx.Client | None, offline: bool) -> Check:
    provider = settings.llm_provider
    if provider == "none":
        return Check("AI model", SKIP, "LLM_PROVIDER=none (keyword understanding only)")
    if offline or http is None:
        return Check("AI model", SKIP, f"{provider}: not checked (--offline)")
    if provider == "ollama":
        base = settings.ollama_base_url.rstrip("/")
        try:
            resp = http.get(f"{base}/api/tags", timeout=3)
            resp.raise_for_status()
            models = {str(m.get("name", "")) for m in resp.json().get("models", [])
                      if isinstance(m, dict)}
        except Exception as exc:
            return Check("AI model", WARN,
                         f"Ollama not reachable at {base} ({exc.__class__.__name__}); "
                         "the bot falls back to keywords",
                         "Install and start Ollama (docs/AI_SETUP.md)")
        wanted = settings.llm_model if ":" in settings.llm_model else f"{settings.llm_model}:latest"
        if wanted in models or settings.llm_model in models:
            return Check("AI model", PASS, f"Ollama up, {settings.llm_model} pulled")
        return Check("AI model", WARN, f"Ollama up but {settings.llm_model} is not pulled",
                     f"Run: ollama pull {settings.llm_model}")
    base = settings.llm_base_url.rstrip("/")
    if not base:
        return Check("AI model", FAIL, "LLM_PROVIDER=openai_compat but LLM_BASE_URL is empty",
                     "Set LLM_BASE_URL (docs/AI_SETUP.md)")
    headers = {"Authorization": f"Bearer {settings.llm_api_key}"} if settings.llm_api_key else {}
    try:
        resp = http.get(f"{base}/models", headers=headers, timeout=5)
        ok = resp.status_code == 200
    except Exception as exc:
        return Check("AI model", WARN, f"{base} not reachable ({exc.__class__.__name__})",
                     "Check LLM_BASE_URL / internet")
    if ok:
        return Check("AI model", PASS, f"openai_compat server answers ({base})")
    return Check("AI model", WARN, f"{base}/models answered HTTP {resp.status_code}",
                 "Check LLM_API_KEY and LLM_BASE_URL")


def check_payments(settings) -> list[Check]:
    methods = [m.value for m in settings.enabled_payment_methods()]
    rows = [Check("Payment methods", PASS if methods else FAIL,
                  f"{', '.join(methods)} (a method with a WARN below may be hidden)"
                  if methods else "none enabled", "" if methods else "Set PAYMENT_METHODS")]
    prod = settings.app_env == "prod"
    if "esewa" in methods:
        if settings.esewa_env == "test":
            rows.append(Check("eSewa", WARN, "test mode" + (" (hidden from customers in prod)"
                                                             if prod else ""),
                              "Set ESEWA_ENV=live with your merchant keys to accept real money"))
        else:
            rows.append(Check("eSewa", PASS, f"live, product code {settings.esewa_product_code}"))
    if "khalti" in methods:
        if not settings.khalti_secret_key:
            rows.append(Check("Khalti", WARN, "KHALTI_SECRET_KEY is empty",
                              "Get a key from Khalti (docs/PAYMENTS_PRINTING_SETUP.md)"))
        elif settings.khalti_env == "test":
            rows.append(Check("Khalti", WARN, "test mode" + (" (hidden from customers in prod)"
                                                              if prod else ""),
                              "Set KHALTI_ENV=live with your live secret key"))
        else:
            rows.append(Check("Khalti", PASS, "live"))
    if "fonepay" in methods:
        if Path(settings.fonepay_qr_image).is_file():
            rows.append(Check("Fonepay QR", PASS, settings.fonepay_qr_image))
        else:
            rows.append(Check("Fonepay QR", WARN,
                              f"{settings.fonepay_qr_image} missing (Fonepay not offered)",
                              "Save your bank's Fonepay QR as data/fonepay_qr.png"))
    return rows


def check_public_url(settings, http: httpx.Client | None, offline: bool,
                     which: Callable[[str], str | None] = shutil.which) -> list[Check]:
    rows: list[Check] = []
    prod = settings.app_env == "prod"
    url = settings.public_base_url.rstrip("/")
    host = urlparse(url).hostname or ""
    bridge_only = (settings.whatsapp_enabled and settings.whatsapp_web_bridge
                   and not settings.messenger_enabled and not settings.instagram_enabled)
    if host in ("localhost", "127.0.0.1", "") or not url.startswith("https://"):
        if not bridge_only:
            rows.append(Check("Public URL", FAIL if prod else WARN,
                              f"{url} is not a public https address (Meta cannot reach it)",
                              "Start a tunnel and set PUBLIC_BASE_URL (docs/DEPLOYMENT.md)"))
        else:
            rows.append(Check("Public URL", WARN,
                              f"{url} is not public: fine for the WhatsApp bridge, but eSewa "
                              "and Khalti cannot send customers back after paying",
                              "Start a tunnel and set PUBLIC_BASE_URL (docs/DEPLOYMENT.md)"))
    elif offline or http is None:
        rows.append(Check("Public URL", SKIP, f"{url}: not checked (--offline)"))
    else:
        try:
            resp = http.get(f"{url}/healthz", timeout=5)
            good = resp.status_code == 200 and resp.json().get("status") == "ok"
        except Exception as exc:
            good, why = False, exc.__class__.__name__
        else:
            why = f"HTTP {resp.status_code}"
        if good:
            rows.append(Check("Public URL", PASS, f"{url}/healthz answers ok"))
        else:
            rows.append(Check("Public URL", WARN, f"{url}/healthz failed ({why})",
                              "Is the app running (make run) and the tunnel up (make tunnel)?"))
    if which("cloudflared"):
        rows.append(Check("cloudflared", PASS, "installed"))
    else:
        rows.append(Check("cloudflared", WARN, "not installed",
                          "macOS: brew install cloudflared (docs/DEPLOYMENT.md)"))
    return rows


# ---------------------------------------------------------------- runner

def run_checks(settings, *, env_path: Path, http: httpx.Client | None,
               offline: bool = False) -> list[Check]:
    rows: list[Check] = [check_python(), check_env_file(env_path)]
    sections: list[Callable[[], Check | list[Check]]] = [
        lambda: check_secrets(settings),
        lambda: check_menu(settings),
        lambda: check_liquor(settings),
        lambda: check_offers(settings),
        lambda: check_login(settings),
        lambda: check_database(settings),
        lambda: check_dir_writable("Excel folder", settings.excel_dir),
        lambda: check_dir_writable("Tickets folder", settings.tickets_dir),
        lambda: check_printer(settings),
        lambda: check_llm(settings, http, offline),
        lambda: check_payments(settings),
        lambda: check_meta_channels(settings),
        lambda: check_whatsapp_bridge(settings, http, offline),
        lambda: check_public_url(settings, http, offline),
    ]
    for section in sections:
        try:
            result = section()
        except Exception as exc:  # a broken check must not hide the others
            result = Check("Internal", FAIL, f"{exc.__class__.__name__}: {exc}")
        rows.extend(result if isinstance(result, list) else [result])
    return rows


def format_table(rows: list[Check], *, color: bool = False) -> str:
    colors = {PASS: "\033[32m", WARN: "\033[33m", FAIL: "\033[31m", SKIP: "\033[90m"}
    width = max(len(r.name) for r in rows)
    lines = [f"{'Check':<{width}}  Result  Details", f"{'-' * width}  ------  {'-' * 40}"]
    for r in rows:
        status = f"{r.status:<6}"
        if color:
            status = f"{colors.get(r.status, '')}{status}\033[0m"
        lines.append(f"{r.name:<{width}}  {status}  {r.detail}")
        if r.fix and r.status in (WARN, FAIL):
            lines.append(f"{'':<{width}}          -> {r.fix}")
    counts = {s: sum(1 for r in rows if r.status == s) for s in (PASS, WARN, FAIL, SKIP)}
    lines.append("")
    lines.append(f"{counts[PASS]} passed, {counts[WARN]} warnings, {counts[FAIL]} failed, "
                 f"{counts[SKIP]} skipped")
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None, *, out: TextIO = sys.stdout,
         http: httpx.Client | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m scripts.doctor",
                                     description=__doc__.split("\n")[0])
    parser.add_argument("--offline", action="store_true",
                        help="skip network checks (Ollama, public URL)")
    parser.add_argument("--env", default=".env", help="path of the .env file (default .env)")
    args = parser.parse_args(argv)

    env_path = Path(args.env)
    try:
        from app.config import Settings

        settings = Settings(_env_file=env_path if env_path.exists() else None)
    except Exception as exc:
        out.write(format_table([check_python(), check_env_file(env_path),
                                Check("Configuration", FAIL, str(exc).replace("\n", " ")[:300],
                                      "Fix the value in .env (see .env.example)")]))
        return 1

    own_http = http is None and not args.offline
    client = httpx.Client() if own_http else http
    try:
        rows = run_checks(settings, env_path=env_path, http=client, offline=args.offline)
    finally:
        if own_http and client is not None:
            client.close()
    color = out is sys.stdout and sys.stdout.isatty() and os.name != "nt"
    out.write(f"Chulo doctor (APP_ENV={settings.app_env})\n\n")
    out.write(format_table(rows, color=color))
    return 1 if any(r.status == FAIL for r in rows) else 0


if __name__ == "__main__":
    if Path.cwd() != ROOT:
        os.chdir(ROOT)
    raise SystemExit(main())
