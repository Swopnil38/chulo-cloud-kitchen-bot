"""scripts/doctor.py: each check and the table/exit code."""
from __future__ import annotations

import io

import httpx
import respx

from scripts import doctor
from scripts.doctor import FAIL, PASS, SKIP, WARN


def by_name(rows):
    return {r.name: r for r in rows}


def test_python_version():
    assert doctor.check_python((3, 10)).status == FAIL
    assert doctor.check_python((3, 11)).status == PASS


def test_env_file(tmp_path):
    assert doctor.check_env_file(tmp_path / ".env").status == WARN
    (tmp_path / ".env").write_text("APP_ENV=dev\n")
    assert doctor.check_env_file(tmp_path / ".env").status == PASS


def test_secrets_warn_in_dev_fail_in_prod(settings):
    s = settings.model_copy(update={"app_secret_key": "", "kitchen_password": ""})
    rows = by_name(doctor.check_secrets(s))
    assert rows["APP_SECRET_KEY"].status == WARN
    assert rows["Kitchen password"].status == WARN
    prod = s.model_copy(update={"app_env": "prod"})
    rows = by_name(doctor.check_secrets(prod))
    assert rows["APP_SECRET_KEY"].status == FAIL
    assert rows["Production config"].status == FAIL


def test_meta_channels_disabled_are_skipped(settings):
    rows = doctor.check_meta_channels(settings)
    assert [r.status for r in rows] == [SKIP, SKIP, SKIP]


def test_meta_channel_enabled_without_tokens_fails(settings):
    s = settings.model_copy(update={"whatsapp_enabled": True, "whatsapp_access_token": "t",
                                    "meta_verify_token": "v", "meta_app_secret": ""})
    rows = by_name(doctor.check_meta_channels(s))
    assert rows["META_VERIFY_TOKEN"].status == PASS
    wa = rows["Meta: WhatsApp"]
    assert wa.status == FAIL
    assert "WHATSAPP_PHONE_NUMBER_ID" in wa.detail and "META_APP_SECRET" in wa.detail
    assert rows["Meta: Messenger"].status == SKIP


def test_meta_channel_enabled_with_tokens_passes(settings):
    s = settings.model_copy(update={"instagram_enabled": True, "instagram_access_token": "t",
                                    "meta_app_secret": "s", "meta_verify_token": "v"})
    assert by_name(doctor.check_meta_channels(s))["Meta: Instagram"].status == PASS


def test_menu_ok_and_broken(settings, tmp_path):
    assert by_name(doctor.check_menu(settings))["Menu"].status == PASS
    bad = tmp_path / "menu.yaml"
    bad.write_text("categories: nope\n")
    s = settings.model_copy(update={"menu_file": str(bad), "faq_file": str(tmp_path / "x.md")})
    rows = by_name(doctor.check_menu(s))
    assert rows["Menu"].status == FAIL
    assert rows["FAQ"].status == WARN


def test_database_writable_and_demo_data(settings, out):
    rows = by_name(doctor.check_database(settings))
    assert rows["Database"].status == PASS and "Demo data" not in rows
    from scripts.seed import seed

    seed(settings, 2, out=out)
    rows = by_name(doctor.check_database(settings))
    assert rows["Demo data"].status == WARN
    prod = settings.model_copy(update={"app_env": "prod"})
    assert by_name(doctor.check_database(prod))["Demo data"].status == FAIL


def test_database_unwritable_fails(settings, tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    s = settings.model_copy(update={"database_url": f"sqlite:///{blocker}/sub/t.db"})
    assert doctor.check_database(s)[0].status == FAIL


def test_dir_writable(tmp_path):
    assert doctor.check_dir_writable("Excel folder", str(tmp_path / "x")).status == PASS
    blocker = tmp_path / "f"
    blocker.write_text("x")
    assert doctor.check_dir_writable("Excel folder", str(blocker / "y")).status == FAIL


def test_printer_backends(settings):
    assert doctor.check_printer(settings).status == PASS
    assert doctor.check_printer(settings.model_copy(update={"printer_backend": "none"})
                                ).status == WARN
    s = settings.model_copy(update={"printer_backend": "escpos_network", "printer_host": ""})
    row = doctor.check_printer(s)
    assert row.status == WARN and "PRINTER_HOST" in row.detail


@respx.mock
def test_llm_ollama_states(settings):
    s = settings.model_copy(update={"llm_provider": "ollama", "llm_model": "qwen2.5:1.5b"})
    route = respx.get("http://127.0.0.1:11434/api/tags")
    with httpx.Client() as http:
        route.mock(return_value=httpx.Response(200, json={"models": [{"name": "qwen2.5:1.5b"}]}))
        assert doctor.check_llm(s, http, False).status == PASS
        route.mock(return_value=httpx.Response(200, json={"models": []}))
        row = doctor.check_llm(s, http, False)
        assert row.status == WARN and "ollama pull qwen2.5:1.5b" in row.fix
        route.mock(side_effect=httpx.ConnectError("down"))
        assert doctor.check_llm(s, http, False).status == WARN
    assert doctor.check_llm(s, None, True).status == SKIP
    assert doctor.check_llm(settings, None, False).status == SKIP   # provider none


def test_llm_openai_compat_needs_url(settings):
    s = settings.model_copy(update={"llm_provider": "openai_compat", "llm_base_url": ""})
    assert doctor.check_llm(s, httpx.Client(), False).status == FAIL


def test_payments(settings, tmp_path):
    rows = by_name(doctor.check_payments(settings))
    assert rows["Payment methods"].status == PASS
    assert rows["eSewa"].status == WARN            # test mode
    assert rows["Khalti"].status == WARN           # no key
    assert rows["Fonepay QR"].status == PASS       # fixture creates it
    s = settings.model_copy(update={"fonepay_qr_image": str(tmp_path / "none.png"),
                                    "payment_methods": "cod,fonepay"})
    rows = by_name(doctor.check_payments(s))
    assert rows["Fonepay QR"].status == WARN and "eSewa" not in rows


@respx.mock
def test_public_url(settings):
    assert doctor.check_public_url(settings, None, False, which=lambda _: None)[0].status == WARN
    prod = settings.model_copy(update={"app_env": "prod"})
    assert doctor.check_public_url(prod, None, False, which=lambda _: None)[0].status == FAIL
    s = settings.model_copy(update={"public_base_url": "https://bot.example.com.np/"})
    route = respx.get("https://bot.example.com.np/healthz")
    with httpx.Client() as http:
        route.mock(return_value=httpx.Response(200, json={"status": "ok"}))
        rows = doctor.check_public_url(s, http, False, which=lambda _: "/usr/bin/cloudflared")
        assert [r.status for r in rows] == [PASS, PASS]
        route.mock(return_value=httpx.Response(502))
        rows = doctor.check_public_url(s, http, False, which=lambda _: None)
        assert [r.status for r in rows] == [WARN, WARN]


def test_format_table_lists_fixes():
    rows = [doctor.Check("A", PASS, "fine"), doctor.Check("B", FAIL, "broken", "do this")]
    text = doctor.format_table(rows)
    assert "-> do this" in text and "1 passed, 0 warnings, 1 failed" in text


def _write_env(tmp_path, extra: str = "") -> str:
    env = tmp_path / ".env"
    env.write_text(
        f"DATABASE_URL=sqlite:///{tmp_path}/d.db\nEXCEL_DIR={tmp_path}/orders\n"
        f"TICKETS_DIR={tmp_path}/tickets\nLLM_PROVIDER=none\nAPP_SECRET_KEY=x\n"
        f"KITCHEN_PASSWORD=y\n{extra}")
    return str(env)


def test_main_offline_exit_codes(tmp_path, monkeypatch):
    for key in ("APP_ENV", "WHATSAPP_ENABLED"):
        monkeypatch.delenv(key, raising=False)
    buf = io.StringIO()
    assert doctor.main(["--offline", "--env", _write_env(tmp_path)], out=buf) == 0
    assert "Chulo doctor" in buf.getvalue()
    buf = io.StringIO()
    env = _write_env(tmp_path, "WHATSAPP_ENABLED=true\n")
    assert doctor.main(["--offline", "--env", env], out=buf) == 1
    assert "Meta: WhatsApp" in buf.getvalue()


def test_main_bad_config_value(tmp_path):
    env = _write_env(tmp_path, "PRINTER_BACKEND=laser\n")
    buf = io.StringIO()
    assert doctor.main(["--offline", "--env", env], out=buf) == 1
    assert "Configuration" in buf.getvalue()


def test_offers_checks(settings, tmp_path):
    assert doctor.check_offers(settings).status == SKIP              # OFFERS_FILE empty
    sample = settings.model_copy(update={"offers_file": "data/offers.yaml"})
    assert doctor.check_offers(sample).status == WARN                # sample offers live
    own = tmp_path / "offers.yaml"
    own.write_text("offers:\n  - {id: free, title: Free delivery, type: free_delivery_over, "
                   "amount: 999}\n", encoding="utf-8")
    assert doctor.check_offers(settings.model_copy(
        update={"offers_file": str(own)})).status == PASS
    own.write_text("offers:\n  - {id: bad, title: Bad, type: cashback}\n", encoding="utf-8")
    row = doctor.check_offers(settings.model_copy(update={"offers_file": str(own)}))
    assert row.status == WARN and "skipped" in row.detail


def test_login_checks(settings):
    assert doctor.check_login(settings).status == PASS
    row = doctor.check_login(settings.model_copy(update={"app_env": "prod"}))
    assert row.status == WARN and "TEST_LOGIN_PHONES" in row.detail and "off" in row.detail
    row = doctor.check_login(settings.model_copy(
        update={"app_env": "prod", "test_login_phones": "9800000011"}))
    assert row.status == PASS and "1 test number" in row.detail
    row = doctor.check_login(settings.model_copy(update={"otp_mode": "sms"}))
    assert row.status == WARN and "SMS" in row.detail
