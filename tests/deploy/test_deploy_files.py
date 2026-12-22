"""Service templates, tunnel ingress, run scripts, Docker, CI and Makefile."""
from __future__ import annotations

import plistlib
import re
import stat
from pathlib import Path

import pytest
import yaml

from app.web.middleware import PUBLIC_EXACT, PUBLIC_PREFIXES, is_public_path
from scripts import autostart, serve
from scripts.autostart import Values

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def values(tmp_path) -> Values:
    return Values(repo=Path("/Users/kitchen/kitchen bot & co"),
                  python="/Users/kitchen/kitchen bot & co/.venv/bin/python",
                  cloudflared="/opt/homebrew/bin/cloudflared",
                  tunnel_config="/Users/kitchen/kitchen bot & co/deploy/cloudflared/config.yml",
                  user="kitchen", log_dir=Path("/Users/kitchen/kitchen bot & co/data/logs"))


# ---------------------------------------------------------------- launchd

def test_launchd_plists_render_to_valid_plists(values):
    files = autostart.render_target("macos", values)
    assert set(files) == {"np.kitchenbot.app.plist", "np.kitchenbot.tunnel.plist",
                          "np.kitchenbot.backup.plist"}
    app = plistlib.loads(files["np.kitchenbot.app.plist"].encode())
    assert app["Label"] == "np.kitchenbot.app"
    assert app["ProgramArguments"] == [values.python, "-m", "scripts.serve"]
    assert app["WorkingDirectory"] == str(values.repo)       # '&' escaped and restored
    assert app["RunAtLoad"] is True and app["KeepAlive"] is True
    assert app["StandardErrorPath"].startswith(str(values.log_dir))
    tunnel = plistlib.loads(files["np.kitchenbot.tunnel.plist"].encode())
    assert tunnel["ProgramArguments"] == [values.cloudflared, "tunnel", "--no-autoupdate",
                                          "--config", values.tunnel_config, "run"]


def test_launchd_without_tunnel(values):
    assert list(autostart.render_target("macos", values, tunnel=False)) == [
        "np.kitchenbot.app.plist", "np.kitchenbot.backup.plist"]


def test_backup_plist_runs_daily(values):
    files = autostart.render_target("macos", values)
    backup = plistlib.loads(files["np.kitchenbot.backup.plist"].encode())
    assert backup["ProgramArguments"][1:] == ["-m", "scripts.backup"]
    assert backup["StartCalendarInterval"] == {"Hour": 23, "Minute": 50}
    assert "KeepAlive" not in backup


def test_render_refuses_unfilled_placeholders(values):
    with pytest.raises(ValueError):
        autostart.render("<string>{{NOPE}}</string>", values, xml=True)


# ---------------------------------------------------------------- systemd

def test_systemd_units_render(values):
    files = autostart.render_target("linux", values)
    app = files["kitchen-bot.service"]
    assert "{{" not in app
    assert f'ExecStart="{values.python}" -m scripts.serve' in app
    assert "Restart=always" in app and "User=kitchen" in app
    assert "WantedBy=multi-user.target" in app
    tunnel = files["kitchen-bot-tunnel.service"]
    assert f'--config "{values.tunnel_config}" run' in tunnel
    for text in files.values():
        sections = re.findall(r"^\[(\w+)\]$", text, re.MULTILINE)
        assert sections == ["Unit", "Service", "Install"]


def test_render_command_writes_files(tmp_path, out):
    assert autostart.main(["render", "--target", "macos", "--out", str(tmp_path)], out) == 0
    assert (tmp_path / "np.kitchenbot.app.plist").exists()


# ---------------------------------------------------------------- uvicorn / run scripts

def test_serve_always_one_worker():
    opts = serve.uvicorn_options("127.0.0.1", 8000)
    assert opts["workers"] == 1 and opts["reload"] is False


@pytest.mark.parametrize("name", ["setup.sh", "run.sh"])
def test_shell_scripts_executable_and_strict(name):
    path = ROOT / "scripts" / name
    assert path.stat().st_mode & stat.S_IXUSR
    text = path.read_text()
    assert text.startswith("#!/usr/bin/env bash") and "set -euo pipefail" in text


def test_windows_scripts_present():
    for rel in ("scripts/setup.ps1", "scripts/run.ps1", "deploy/windows/install-tasks.ps1",
                "deploy/windows/keep-running.ps1"):
        text = (ROOT / rel).read_text()
        assert "scripts.serve" in text or "keep-running" in rel or "setup" in rel
    assert "-AtLogOn" in (ROOT / "deploy/windows/install-tasks.ps1").read_text()


# ---------------------------------------------------------------- Cloudflare tunnel

def _ingress():
    return yaml.safe_load((ROOT / "deploy/cloudflared/config.example.yml").read_text())["ingress"]


def _route(path: str) -> str:
    for rule in _ingress():
        if "path" not in rule:
            return rule["service"]
        if re.search(rule["path"], path):
            return rule["service"]
    return "none"


@pytest.mark.parametrize("path", ["/webhooks/whatsapp", "/webhooks/messenger", "/pay/esewa/abc",
                                  "/pay/fonepay/qr.png", "/healthz", "/", "/privacy",
                                  "/static/og.png", "/o/abc.def", "/shop/liquor", "/p/MOMO-VEG",
                                  "/track/CK-1?t=x", "/api/store/quote", "/profile/addresses",
                                  "/static/store/store.js", "/static/icons/192.png",
                                  "/static/menu/momo.webp", "/search", "/cart", "/checkout",
                                  "/orders", "/orders/lookup", "/profile", "/login",
                                  "/login/verify", "/logout", "/manifest.webmanifest", "/sw.js"])
def test_tunnel_exposes_public_paths(path):
    assert _route(path) == "http://127.0.0.1:8000"
    assert is_public_path(path)          # the app's own guard agrees


@pytest.mark.parametrize("path", ["/kitchen", "/kitchen/orders/1", "/static/x.css",
                                  "/healthz/x", "/webhooks", "/payment", "/internal/x",
                                  "/privacy/x", "/static/og.png.bak", "//kitchen", "/o",
                                  "/order", "/shop", "/cartx", "/sw.js.map", "/checkout/x",
                                  "/static/storex/a.js"])
def test_tunnel_hides_everything_else(path):
    assert _route(path) == "http_status:404"


def test_tunnel_matches_the_app_public_paths():
    # every path the app treats as public is also routed by the example tunnel config
    for path in PUBLIC_EXACT:
        assert _route(path) == "http://127.0.0.1:8000", path
    for prefix in PUBLIC_PREFIXES:
        assert _route(prefix + "x") == "http://127.0.0.1:8000", prefix


def test_tunnel_last_rule_is_catch_all():
    rules = _ingress()
    assert rules[-1] == {"service": "http_status:404"}
    assert all("hostname" in r for r in rules[:-1])


def test_tunnel_secrets_are_gitignored():
    ignore = (ROOT / ".gitignore").read_text()
    for line in ("deploy/cloudflared/*.json", "deploy/cloudflared/config.yml", "backups/", ".env"):
        assert line in ignore.splitlines()


# ---------------------------------------------------------------- Docker, CI, Makefile

def test_docker_files():
    df = (ROOT / "Dockerfile").read_text()
    assert "USER kitchen" in df and "scripts.serve" in df and "python:3.13-slim" in df
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    assert set(compose["services"]) == {"app", "ollama"}
    assert compose["services"]["app"]["ports"] == ["127.0.0.1:8000:8000"]
    assert ".env" in (ROOT / ".dockerignore").read_text().splitlines()


def test_ci_workflow_matrix():
    ci = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())
    job = ci["jobs"]["test"]
    assert job["strategy"]["matrix"]["python-version"] == ["3.11", "3.13"]
    runs = " ".join(step.get("run", "") for step in job["steps"])
    assert "ruff check ." in runs and "pytest -q" in runs


def test_makefile_targets():
    text = (ROOT / "Makefile").read_text()
    targets = set(re.findall(r"^([a-z][a-z-]*):", text, re.MULTILINE))
    for t in ("setup", "install", "dev", "run", "test", "lint", "fmt", "seed", "chat",
              "print-test", "doctor", "tunnel-dev", "tunnel", "backup", "purge", "reset-db",
              "autostart-install", "docker-build", "docker-run", "check-docs"):
        assert t in targets, t
    for line in text.splitlines():
        assert not line.startswith("        "), "Makefile recipes must use tabs"


def test_no_tracked_secrets_in_templates():
    for rel in ("deploy/cloudflared/config.example.yml", "docker-compose.yml"):
        text = (ROOT / rel).read_text()
        assert not re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
                             text)
