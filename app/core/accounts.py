"""Web store accounts: log in with a Nepali mobile number and a one-time code.

Logging in is optional; guests order with name and phone at checkout. A signed-in customer gets
their saved name and addresses filled in at checkout and sees all orders placed with their
number (website and chat) on the Orders tab.

Codes go through an ``OtpSender``:

* ``OTP_MODE=test`` (default): ``TestOtpSender`` sends nothing and the code is always
  ``TEST_OTP_CODE``. For trying the shop without SMS costs. Only the numbers in
  ``TEST_LOGIN_PHONES`` may log in (empty = login is off); the login page shows the code only
  after one of them is typed. Everyone else is told login is coming soon and orders as a guest.
* ``OTP_MODE=sms``: ``SmsOtpSender`` is the place to plug in a Nepali SMS gateway (Sparrow SMS,
  Aakash SMS). It is a stub: until it is written, OTP_MODE=sms refuses to send and the doctor
  says so. See docs/WEB_STORE.md, "Real SMS codes later".

Safety: codes and session tokens are stored only as HMAC hashes. A number may request
OTP_CODES_PER_PHONE_HOUR codes per hour; after OTP_MAX_ATTEMPTS wrong codes it is locked for
OTP_LOCKOUT_MINUTES. The browser cookie is "<token>.<signature>" (httponly, SameSite=Lax, Secure
when the site is https) and lasts CUSTOMER_SESSION_DAYS; logging out deletes it on the server.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.contracts import Channel
from app.core import clock
from app.core.weborder import link_secret
from app.db import repo
from app.db.models import CustomerAddress, CustomerLogin, OtpChallenge

log = logging.getLogger(__name__)

COOKIE = "chulo_login"
LOGIN_CLOSED = "Login is coming soon. You can still order as a guest."
MAX_ADDRESSES = 5
MAX_LABEL = 30


class OtpError(RuntimeError):
    """The code could not be sent."""


class OtpSender(Protocol):
    """Delivers a login code to a Nepali mobile number (10 digits, 98XXXXXXXX)."""

    mode: str

    def make_code(self) -> str: ...

    async def send(self, phone: str, code: str) -> None: ...


class TestOtpSender:
    """OTP_MODE=test: no SMS; every code is TEST_OTP_CODE."""

    __test__ = False      # not a pytest test class
    mode = "test"

    def __init__(self, code: str) -> None:
        self.code = code

    def make_code(self) -> str:
        return self.code

    async def send(self, phone: str, code: str) -> None:
        log.info("test login code for %s******%s (no SMS sent)", phone[:2], phone[-2:])


class SmsOtpSender:
    """OTP_MODE=sms: a random 6-digit code by SMS. NOT IMPLEMENTED YET.

    To plug in a provider, implement ``send`` with the provider's HTTP API through
    ``httpx.AsyncClient`` and raise ``OtpError`` on failure. Nepali gateways, for example:

    * Sparrow SMS: POST https://api.sparrowsms.com/v2/sms/ with token, from (sender id),
      to (98XXXXXXXX) and text.
    * Aakash SMS: POST https://sms.aakashsms.com/sms/v3/send with auth_token, to and text.

    Use SMS_PROVIDER, SMS_API_TOKEN and SMS_SENDER_ID from settings. Keep the message short:
    "<code> is your <kitchen> login code. It expires in 10 minutes."
    """

    mode = "sms"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def make_code(self) -> str:
        return f"{secrets.randbelow(1_000_000):06d}"

    async def send(self, phone: str, code: str) -> None:
        raise OtpError("SMS login codes are not set up yet (OTP_MODE=sms needs an SMS "
                       "provider, see docs/WEB_STORE.md)")


def build_sender(settings: Settings) -> OtpSender:
    if settings.otp_mode == "sms":
        return SmsOtpSender(settings)
    return TestOtpSender(settings.test_otp_code)


# ---------------------------------------------------------------- results

@dataclass(frozen=True, slots=True)
class CodeResult:
    ok: bool
    error: str = ""
    closed: bool = False      # this number may not log in (test mode, not on the list)


@dataclass(frozen=True, slots=True)
class VerifyResult:
    customer_id: int | None
    error: str = ""
    locked: bool = False
    closed: bool = False


@dataclass(frozen=True, slots=True)
class Account:
    customer_id: int
    phone: str
    name: str
    addresses: tuple[SavedAddress, ...]


@dataclass(frozen=True, slots=True)
class SavedAddress:
    id: int
    label: str
    address: str
    landmark: str


# ---------------------------------------------------------------- service

def _secret(settings: Settings) -> bytes:
    return hashlib.sha256(b"store-login." + link_secret(settings)).digest()


def _utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


class AccountService:
    def __init__(self, *, settings: Settings, session_factory: sessionmaker[Session],
                 sender: OtpSender | None = None, now=clock.utcnow) -> None:
        self.settings = settings
        self.session_factory = session_factory
        self.sender = sender or build_sender(settings)
        self.now = now

    @property
    def test_mode(self) -> bool:
        return self.sender.mode == "test"

    def login_allowed(self, phone: str) -> bool:
        """Real codes: anyone. Test mode: only TEST_LOGIN_PHONES (the code is not secret)."""
        return not self.test_mode or phone in self.settings.test_login_phone_set

    def _hash(self, purpose: str, value: str) -> str:
        return hmac.new(_secret(self.settings), f"{purpose}:{value}".encode(),
                        hashlib.sha256).hexdigest()

    # ------------------------------------------------------------ codes

    def _locked_until(self, db: Session, phone: str, now: datetime) -> datetime | None:
        until = db.scalar(select(func.max(OtpChallenge.locked_until))
                          .where(OtpChallenge.phone == phone))
        if until is not None and _utc(until) > now:
            return _utc(until)
        return None

    async def request_code(self, phone: str) -> CodeResult:
        s = self.settings
        if not self.login_allowed(phone):
            return CodeResult(False, LOGIN_CLOSED, closed=True)
        now = self.now()
        with self.session_factory() as db, db.begin():
            until = self._locked_until(db, phone, now)
            if until is not None:
                mins = max(1, int((until - now).total_seconds() // 60) + 1)
                return CodeResult(False, f"Too many wrong codes. Try again in {mins} minutes.")
            recent = db.scalar(select(func.count(OtpChallenge.id)).where(
                OtpChallenge.phone == phone,
                OtpChallenge.created_at >= now - timedelta(hours=1))) or 0
            if recent >= s.otp_codes_per_phone_hour:
                return CodeResult(False, "Too many codes asked for this number. Try again in "
                                         "an hour.")
            code = self.sender.make_code()
            # older unused codes for this number stop working
            for old in db.scalars(select(OtpChallenge).where(OtpChallenge.phone == phone,
                                                             OtpChallenge.used.is_(False))):
                old.used = True
            db.add(OtpChallenge(phone=phone, code_hash=self._hash("otp", f"{phone}:{code}"),
                                attempts=0, used=False, created_at=now,
                                expires_at=now + timedelta(minutes=s.otp_minutes)))
        try:
            await self.sender.send(phone, code)
        except OtpError as exc:
            log.warning("login code not sent: %s", exc)
            return CodeResult(False, "We could not send a code right now. Order as a guest, "
                                     "or try again later.")
        except Exception:
            log.exception("login code sender failed")
            return CodeResult(False, "We could not send a code right now. Order as a guest, "
                                     "or try again later.")
        return CodeResult(True)

    def verify_code(self, phone: str, code: str) -> VerifyResult:
        s = self.settings
        if not self.login_allowed(phone):
            return VerifyResult(None, LOGIN_CLOSED, closed=True)
        now = self.now()
        code = "".join(ch for ch in code if ch.isdigit())[:8]
        with self.session_factory() as db, db.begin():
            if self._locked_until(db, phone, now) is not None:
                return VerifyResult(None, "Too many wrong codes. Ask for a new code later.",
                                    locked=True)
            ch = db.scalar(select(OtpChallenge).where(OtpChallenge.phone == phone,
                                                      OtpChallenge.used.is_(False))
                           .order_by(OtpChallenge.id.desc()))
            if ch is None or _utc(ch.expires_at) <= now:
                return VerifyResult(None, "This code has expired. Ask for a new one.")
            if not hmac.compare_digest(ch.code_hash, self._hash("otp", f"{phone}:{code}")):
                ch.attempts += 1
                left = s.otp_max_attempts - ch.attempts
                if left <= 0:
                    ch.used = True
                    ch.locked_until = now + timedelta(minutes=s.otp_lockout_minutes)
                    log.warning("login locked for %s******%s after %d wrong codes",
                                phone[:2], phone[-2:], ch.attempts)
                    return VerifyResult(None, f"Too many wrong codes. Try again in "
                                              f"{s.otp_lockout_minutes} minutes.", locked=True)
                return VerifyResult(None, f"That code is not right. {left} "
                                          f"{'try' if left == 1 else 'tries'} left.")
            ch.used = True
            customer = repo.get_or_create_customer(db, Channel.WEB, phone)
            if not customer.phone:
                customer.phone = phone
            return VerifyResult(customer.id)

    # ------------------------------------------------------------ sessions

    def start_session(self, customer_id: int) -> str:
        """A new login; returns the cookie value."""
        now = self.now()
        token = secrets.token_urlsafe(32)
        with self.session_factory() as db, db.begin():
            db.add(CustomerLogin(token_hash=self._hash("session", token),
                                 customer_id=customer_id, created_at=now, last_seen_at=now,
                                 expires_at=now + timedelta(
                                     days=self.settings.customer_session_days)))
            # housekeeping: expired logins and old codes
            db.execute(delete(CustomerLogin).where(CustomerLogin.expires_at < now))
            db.execute(delete(OtpChallenge).where(
                OtpChallenge.created_at < now - timedelta(days=2)))
        return f"{token}.{self._sign(token)}"

    def _sign(self, token: str) -> str:
        return self._hash("cookie", token)[:32]

    def _token(self, cookie: str | None) -> str | None:
        if not cookie or len(cookie) > 120 or "." not in cookie:
            return None
        token, _, sig = cookie.rpartition(".")
        if not hmac.compare_digest(self._sign(token).encode(), sig.encode()):
            return None
        return token

    def account(self, cookie: str | None) -> Account | None:
        token = self._token(cookie)
        if token is None:
            return None
        now = self.now()
        with self.session_factory() as db, db.begin():
            login = db.scalar(select(CustomerLogin).where(
                CustomerLogin.token_hash == self._hash("session", token)))
            if login is None or _utc(login.expires_at) <= now:
                return None
            if now - _utc(login.last_seen_at) > timedelta(minutes=10):
                login.last_seen_at = now
            return self._account(db, login.customer_id)

    def _account(self, db: Session, customer_id: int) -> Account | None:
        from app.db.models import Customer

        cust = db.get(Customer, customer_id)
        if cust is None:
            return None
        rows = db.scalars(select(CustomerAddress).where(
            CustomerAddress.customer_id == customer_id).order_by(CustomerAddress.id))
        return Account(customer_id=cust.id, phone=cust.phone or cust.channel_user_id,
                       name=cust.name or "",
                       addresses=tuple(SavedAddress(a.id, a.label, a.address, a.landmark)
                                       for a in rows))

    def end_session(self, cookie: str | None) -> None:
        token = self._token(cookie)
        if token is None:
            return
        with self.session_factory() as db, db.begin():
            db.execute(delete(CustomerLogin).where(
                CustomerLogin.token_hash == self._hash("session", token)))

    # ------------------------------------------------------------ profile

    def set_name(self, customer_id: int, name: str) -> None:
        from app.db.models import Customer

        with self.session_factory() as db, db.begin():
            cust = db.get(Customer, customer_id)
            if cust is not None:
                cust.name = name

    def add_address(self, customer_id: int, address: str, landmark: str = "",
                    label: str = "") -> bool:
        """Saves an address unless the same one is saved already. False when the list is
        full."""
        with self.session_factory() as db, db.begin():
            rows = list(db.scalars(select(CustomerAddress).where(
                CustomerAddress.customer_id == customer_id)))
            for row in rows:
                if row.address.lower() == address.lower():
                    if landmark and row.landmark != landmark:
                        row.landmark = landmark
                    return True
            if len(rows) >= MAX_ADDRESSES:
                return False
            db.add(CustomerAddress(customer_id=customer_id, address=address,
                                   landmark=landmark, label=label[:MAX_LABEL],
                                   created_at=self.now()))
        return True

    def delete_address(self, customer_id: int, address_id: int) -> None:
        with self.session_factory() as db, db.begin():
            db.execute(delete(CustomerAddress).where(CustomerAddress.id == address_id,
                                                     CustomerAddress.customer_id ==
                                                     customer_id))
