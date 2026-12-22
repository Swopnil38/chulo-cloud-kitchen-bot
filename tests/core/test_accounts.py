"""Web store login: test-mode codes, lockout, rate limit, sessions, saved addresses."""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from app.core.accounts import (
    AccountService,
    OtpError,
    SmsOtpSender,
    TestOtpSender,
    build_sender,
)

PHONE = "9800000001"


class Clock:
    def __init__(self) -> None:
        self.t = datetime(2026, 12, 22, 6, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.t

    def tick(self, **kw) -> None:
        self.t += timedelta(**kw)


class Recorder(TestOtpSender):
    def __init__(self) -> None:
        super().__init__("123456")
        self.sent: list[tuple[str, str]] = []

    async def send(self, phone: str, code: str) -> None:
        self.sent.append((phone, code))


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def svc(container, clock) -> AccountService:
    return AccountService(settings=container.settings,
                          session_factory=container.session_factory, now=clock)


@pytest.fixture
def container(make_container):
    return make_container(test_login_phones=f"{PHONE},9800000002")


def run(coro):
    return asyncio.run(coro)


def login(svc: AccountService, phone: str = PHONE) -> int:
    assert run(svc.request_code(phone)).ok
    res = svc.verify_code(phone, "123456")
    assert res.customer_id is not None
    return res.customer_id


def test_build_sender_by_mode(settings) -> None:
    assert isinstance(build_sender(settings), TestOtpSender)
    sms = build_sender(settings.model_copy(update={"otp_mode": "sms"}))
    assert isinstance(sms, SmsOtpSender)
    assert len(sms.make_code()) == 6
    with pytest.raises(OtpError):
        run(sms.send(PHONE, "123456"))


def test_test_mode_uses_fixed_code_and_sends_no_sms(container, clock) -> None:
    rec = Recorder()
    svc = AccountService(settings=container.settings,
                         session_factory=container.session_factory, sender=rec, now=clock)
    assert svc.test_mode
    assert run(svc.request_code(PHONE)).ok
    assert rec.sent == [(PHONE, "123456")]
    assert svc.verify_code(PHONE, "123 456").customer_id is not None


def test_test_mode_refuses_numbers_not_on_the_allowlist(container, clock) -> None:
    rec = Recorder()
    svc = AccountService(settings=container.settings,
                         session_factory=container.session_factory, sender=rec, now=clock)
    assert svc.login_allowed(PHONE) and not svc.login_allowed("9811111111")
    res = run(svc.request_code("9811111111"))
    assert not res.ok and res.closed and "coming soon" in res.error
    assert rec.sent == []
    res = svc.verify_code("9811111111", "123456")
    assert res.customer_id is None and res.closed


def test_sms_mode_ignores_the_allowlist(container, clock) -> None:
    s = container.settings.model_copy(update={"otp_mode": "sms", "test_login_phones": ""})
    svc = AccountService(settings=s, session_factory=container.session_factory, now=clock)
    assert svc.login_allowed("9811111111")


def test_sms_mode_without_provider_fails_politely(container, clock) -> None:
    s = container.settings.model_copy(update={"otp_mode": "sms"})
    svc = AccountService(settings=s, session_factory=container.session_factory, now=clock)
    res = run(svc.request_code(PHONE))
    assert not res.ok and "guest" in res.error


def test_wrong_code_counts_down_then_locks(svc, clock) -> None:
    assert run(svc.request_code(PHONE)).ok
    for left in (4, 3, 2, 1):
        res = svc.verify_code(PHONE, "000000")
        assert res.customer_id is None and f"{left} tr" in res.error
    res = svc.verify_code(PHONE, "000000")
    assert res.locked
    # locked: the right code and new codes are refused
    assert svc.verify_code(PHONE, "123456").locked
    assert not run(svc.request_code(PHONE)).ok
    clock.tick(minutes=svc.settings.otp_lockout_minutes + 1)
    assert login(svc)


def test_code_expires_and_is_single_use(svc, clock) -> None:
    assert run(svc.request_code(PHONE)).ok
    clock.tick(minutes=svc.settings.otp_minutes + 1)
    assert "expired" in svc.verify_code(PHONE, "123456").error
    assert run(svc.request_code(PHONE)).ok
    assert svc.verify_code(PHONE, "123456").customer_id
    assert svc.verify_code(PHONE, "123456").customer_id is None


def test_codes_per_phone_per_hour(svc, clock) -> None:
    for _ in range(svc.settings.otp_codes_per_phone_hour):
        assert run(svc.request_code(PHONE)).ok
    res = run(svc.request_code(PHONE))
    assert not res.ok and "hour" in res.error
    assert run(svc.request_code("9800000002")).ok      # other numbers are not affected
    clock.tick(minutes=61)
    assert run(svc.request_code(PHONE)).ok


def test_session_cookie_roundtrip_expiry_and_logout(svc, clock) -> None:
    cid = login(svc)
    cookie = svc.start_session(cid)
    acc = svc.account(cookie)
    assert acc is not None and acc.phone == PHONE and acc.customer_id == cid
    token, _, sig = cookie.rpartition(".")
    assert svc.account(token + ".x" + sig[1:]) is None           # bad signature
    assert svc.account(None) is None and svc.account("junk") is None
    clock.tick(days=29)
    assert svc.account(cookie) is not None
    clock.tick(days=2)
    assert svc.account(cookie) is None                           # 30 days are over
    cookie = svc.start_session(cid)
    svc.end_session(cookie)
    assert svc.account(cookie) is None


def test_same_customer_as_web_orders(svc, container) -> None:
    from app.contracts import Channel
    from app.db import repo

    cid = login(svc)
    with container.session_factory() as db, db.begin():
        assert repo.get_or_create_customer(db, Channel.WEB, PHONE).id == cid


def test_profile_name_and_addresses(svc) -> None:
    cid = login(svc)
    cookie = svc.start_session(cid)
    svc.set_name(cid, "Sita Sharma")
    assert svc.add_address(cid, "Baneshwor, house 12", "near the temple", "Home")
    assert svc.add_address(cid, "baneshwor, HOUSE 12")              # duplicate: kept once
    acc = svc.account(cookie)
    assert acc.name == "Sita Sharma" and len(acc.addresses) == 1
    assert acc.addresses[0].label == "Home"
    for i in range(4):
        assert svc.add_address(cid, f"Street {i}, Lalitpur")
    assert not svc.add_address(cid, "One too many, Kathmandu")
    svc.delete_address(cid, acc.addresses[0].id)
    svc.delete_address(cid + 99, svc.account(cookie).addresses[0].id)  # not theirs: no-op
    assert len(svc.account(cookie).addresses) == 4


def test_codes_and_tokens_are_not_stored_in_clear(svc, container) -> None:
    from sqlalchemy import select

    from app.db.models import CustomerLogin, OtpChallenge

    cookie = svc.start_session(login(svc))
    with container.session_factory() as db:
        assert all("123456" not in c.code_hash for c in db.scalars(select(OtpChallenge)))
        assert all(cookie.split(".")[0] != r.token_hash for r in db.scalars(
            select(CustomerLogin)))


def test_settings_reject_bad_test_code(settings) -> None:
    from pydantic import ValidationError

    from app.config import Settings

    with pytest.raises(ValidationError):
        Settings(_env_file=None, test_otp_code="12ab")
