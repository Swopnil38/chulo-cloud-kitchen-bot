"""WhatsApp web bridge operations: doctor rows, autostart files, setup, Makefile, gitignore."""
from __future__ import annotations

import io
import json
import plistlib
import subprocess
from pathlib import Path

import httpx
import pytest
import respx

from app.web.middleware import is_public_path
from scripts import autostart, doctor, setup_env
from scripts.autostart import Values
from scripts.doctor import FAIL, PASS, SKIP, WARN

ROOT = Path(__file__).resolve().parents[2]
BRIDGE = ROOT / "bridge" / "whatsapp-web"
WEB = {"whatsapp_enabled": True, "whatsapp_provider": "web_bridge", "bridge_token": "t"}


def by_name(rows):
    return {r.name: r for r in rows}


@pytest.fixture
def installed(tmp_path) -> Path:
    (tmp_path / "node_modules" / "@whiskeysockets" / "baileys").mkdir(parents=True)
    return tmp_path


# ---------------------------------------------------------------- doctor

def test_doctor_has_no_bridge_rows_for_cloud_api(settings):
    assert doctor.check_whatsapp_bridge(settings, None, False) == []


@respx.mock
def test_doctor_bridge_linked(settings, installed):
    s = settings.model_copy(update=WEB)
    respx.get("http://127.0.0.1:3001/health").mock(
        return_value=httpx.Response(200, json={"connected": True, "me": "9779811111111"}))
    with httpx.Client() as http:
        rows = by_name(doctor.check_whatsapp_bridge(s, http, False, node_version=lambda: 22,
                                                    bridge_dir=installed))
    assert rows["WhatsApp bridge"].status == WARN          # always shows the risk
    assert rows["BRIDGE_TOKEN"].status == PASS
    assert rows["Node.js"].status == PASS
    assert rows["Bridge packages"].status == PASS
    assert rows["Bridge link"].status == PASS and "9779811111111" in rows["Bridge link"].detail


@respx.mock
def test_doctor_bridge_not_linked_or_down(settings, installed):
    s = settings.model_copy(update=WEB)
    route = respx.get("http://127.0.0.1:3001/health")
    with httpx.Client() as http:
        route.mock(return_value=httpx.Response(200, json={"connected": False, "me": None}))
        rows = by_name(doctor.check_whatsapp_bridge(s, http, False, node_version=lambda: 22,
                                                    bridge_dir=installed))
        assert rows["Bridge link"].status == WARN and "/qr" in rows["Bridge link"].fix
        route.mock(side_effect=httpx.ConnectError("refused"))
        rows = by_name(doctor.check_whatsapp_bridge(s, http, False, node_version=lambda: 22,
                                                    bridge_dir=installed))
        assert rows["Bridge link"].status == WARN and "make bridge" in rows["Bridge link"].fix


def test_doctor_bridge_failures(settings, tmp_path):
    s = settings.model_copy(update={**WEB, "bridge_token": "", "whatsapp_enabled": False})
    rows = by_name(doctor.check_whatsapp_bridge(s, None, True, node_version=lambda: 18,
                                                bridge_dir=tmp_path))
    assert rows["WhatsApp"].status == FAIL
    assert rows["BRIDGE_TOKEN"].status == FAIL
    assert rows["Node.js"].status == FAIL and "18" in rows["Node.js"].detail
    assert rows["Bridge packages"].status == FAIL
    assert rows["Bridge link"].status == SKIP
    missing = by_name(doctor.check_whatsapp_bridge(s, None, True, node_version=lambda: None,
                                                   bridge_dir=tmp_path))
    assert missing["Node.js"].detail == "node not found"


def test_doctor_meta_rows_in_bridge_mode(settings):
    rows = by_name(doctor.check_meta_channels(settings.model_copy(update=WEB)))
    assert rows["Meta: WhatsApp"].status == SKIP
    assert "META_VERIFY_TOKEN" not in rows       # no Meta webhook to verify


def test_public_url_only_warns_for_bridge_only_prod(settings):
    prod = settings.model_copy(update={**WEB, "app_env": "prod"})
    [row, _] = doctor.check_public_url(prod, None, False, which=lambda _: None)
    assert row.status == WARN and "eSewa" in row.detail


def test_node_major_parses_the_version(monkeypatch):
    class Done:
        stdout = "v22.12.0\n"
    monkeypatch.setattr(doctor.subprocess, "run", lambda *a, **k: Done())
    assert doctor.node_major(lambda _: "/usr/local/bin/node") == 22
    assert doctor.node_major(lambda _: None) is None

    def boom(*a, **k):
        raise subprocess.TimeoutExpired("node", 5)
    monkeypatch.setattr(doctor.subprocess, "run", boom)
    assert doctor.node_major(lambda _: "/usr/local/bin/node") is None


# ---------------------------------------------------------------- autostart

@pytest.fixture
def values() -> Values:
    return Values(repo=Path("/Users/kitchen/chulo"), python="/Users/kitchen/chulo/.venv/bin/python",
                  cloudflared="/usr/local/bin/cloudflared",
                  tunnel_config="/Users/kitchen/chulo/deploy/cloudflared/config.yml",
                  user="kitchen", log_dir=Path("/Users/kitchen/chulo/data/logs"),
                  node="/usr/local/bin/node")


def test_bridge_plist_only_when_asked(values):
    assert "np.kitchenbot.whatsapp-bridge.plist" not in autostart.render_target("macos", values)
    files = autostart.render_target("macos", values, bridge=True)
    plist = plistlib.loads(files["np.kitchenbot.whatsapp-bridge.plist"].encode())
    assert plist["ProgramArguments"] == ["/usr/local/bin/node", "bridge/whatsapp-web/index.js"]
    assert plist["WorkingDirectory"] == "/Users/kitchen/chulo"
    assert plist["KeepAlive"] is True and plist["RunAtLoad"] is True


def test_bridge_systemd_unit(values):
    files = autostart.render_target("linux", values, bridge=True)
    unit = files["kitchen-bot-whatsapp-bridge.service"]
    assert 'ExecStart="/usr/local/bin/node" bridge/whatsapp-web/index.js' in unit
    assert "{{" not in unit


def test_render_command_follows_the_bridge_flag(tmp_path):
    out = io.StringIO()
    assert autostart.main(["render", "--target", "macos", "--out", str(tmp_path), "--no-tunnel",
                           "--bridge"], out=out) == 0
    assert (tmp_path / "np.kitchenbot.whatsapp-bridge.plist").exists()
    other = tmp_path / "nb"
    autostart.main(["render", "--target", "macos", "--out", str(other), "--no-tunnel",
                    "--no-bridge"], out=out)
    assert not (other / "np.kitchenbot.whatsapp-bridge.plist").exists()


def test_bridge_wanted_reads_env(tmp_path):
    env = tmp_path / ".env"
    env.write_text("WHATSAPP_ENABLED=true\nWHATSAPP_PROVIDER=web_bridge\n")
    assert autostart.bridge_wanted(env) is True
    env.write_text("WHATSAPP_ENABLED=true\n")
    assert autostart.bridge_wanted(env) is False


# ---------------------------------------------------------------- setup, files, routes

def test_setup_env_generates_a_bridge_token(tmp_path):
    example = tmp_path / ".env.example"
    example.write_text("BRIDGE_TOKEN=\n")
    made = setup_env.prepare(tmp_path / ".env", example, io.StringIO())
    token = made["BRIDGE_TOKEN"]
    assert len(token) == 48 and all(c in "0123456789abcdef" for c in token)


def test_env_example_defaults_to_the_cloud_api():
    text = (ROOT / ".env.example").read_text()
    assert "WHATSAPP_PROVIDER=cloud_api" in text
    for key in ("BRIDGE_URL=http://127.0.0.1:3001", "BRIDGE_TOKEN=", "BRIDGE_PORT=3001"):
        assert key in text


def test_gitignore_keeps_the_whatsapp_session_secret():
    text = (ROOT / ".gitignore").read_text()
    assert "data/wa-auth/" in text and "bridge/whatsapp-web/node_modules/" in text


def test_bridge_package_pins_baileys_and_node():
    pkg = json.loads((BRIDGE / "package.json").read_text())
    assert pkg["engines"]["node"] == ">=20"
    version = pkg["dependencies"]["@whiskeysockets/baileys"]
    assert version[0].isdigit(), "pin an exact Baileys version"
    lock = json.loads((BRIDGE / "package-lock.json").read_text())
    assert lock["packages"]["node_modules/@whiskeysockets/baileys"]["version"] == version


def test_makefile_has_bridge_targets():
    text = (ROOT / "Makefile").read_text()
    for target in ("bridge:", "bridge-install:", "bridge-qr:", "bridge-test:"):
        assert f"\n{target}" in text


def test_internal_routes_stay_off_the_tunnel():
    assert not is_public_path("/internal/whatsapp-web/inbound")


def test_bridge_listens_on_loopback_only():
    text = (BRIDGE / "lib" / "config.js").read_text()
    assert "host: '127.0.0.1'" in text
    assert "BRIDGE_HOST" not in text


def test_setup_env_generates_a_web_order_secret(tmp_path):
    example = tmp_path / ".env.example"
    example.write_text("WEB_ORDER_SECRET=\n")
    made = setup_env.prepare(tmp_path / ".env", example, io.StringIO())
    assert len(made["WEB_ORDER_SECRET"]) >= 40
    assert "WEB_ORDER_SECRET=\n" in (ROOT / ".env.example").read_text()
