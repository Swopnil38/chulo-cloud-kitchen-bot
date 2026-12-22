"""Install the bot (and the Cloudflare tunnel) as services that start automatically.

    python -m scripts.autostart install   [--no-tunnel] [--tunnel-config PATH]
                                          [--bridge | --no-bridge]
    python -m scripts.autostart uninstall
    python -m scripts.autostart render --target macos|linux --out deploy/out

macOS: LaunchAgents in ~/Library/LaunchAgents (start at login, restart when stopped) and a
daily 23:50 backup.
With WHATSAPP_PROVIDER=web_bridge in .env the WhatsApp web bridge (Node.js) is added too.
Linux: systemd units (install needs sudo; prints the commands when not root).
Windows: use deploy/windows/install-tasks.ps1 instead.
"""
from __future__ import annotations

import argparse
import getpass
import os
import plistlib
import shutil
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent
DEPLOY = ROOT / "deploy"
LAUNCHD_FILES = {"app": "np.kitchenbot.app.plist", "tunnel": "np.kitchenbot.tunnel.plist",
                 "backup": "np.kitchenbot.backup.plist",
                 "bridge": "np.kitchenbot.whatsapp-bridge.plist"}
SYSTEMD_FILES = {"app": "kitchen-bot.service", "tunnel": "kitchen-bot-tunnel.service",
                 "bridge": "kitchen-bot-whatsapp-bridge.service"}


@dataclass(frozen=True, slots=True)
class Values:
    repo: Path
    python: str
    cloudflared: str
    tunnel_config: str
    user: str
    log_dir: Path
    node: str = "/usr/local/bin/node"

    def mapping(self) -> dict[str, str]:
        return {
            "REPO": str(self.repo), "PYTHON": self.python, "CLOUDFLARED": self.cloudflared,
            "TUNNEL_CONFIG": self.tunnel_config, "USER": self.user, "LOG_DIR": str(self.log_dir),
            "NODE": self.node,
        }


def default_values(repo: Path = ROOT, *, tunnel_config: str | None = None) -> Values:
    venv_python = repo / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    python = str(venv_python if venv_python.exists() else Path(sys.executable))
    cloudflared = shutil.which("cloudflared") or "/opt/homebrew/bin/cloudflared"
    return Values(
        repo=repo, python=python, cloudflared=cloudflared,
        tunnel_config=tunnel_config or str(repo / "deploy" / "cloudflared" / "config.yml"),
        user=getpass.getuser(), log_dir=repo / "data" / "logs",
        node=shutil.which("node") or "/usr/local/bin/node",
    )


def bridge_wanted(env_file: Path = ROOT / ".env") -> bool:
    """True when .env selects the WhatsApp web bridge (WHATSAPP_PROVIDER=web_bridge)."""
    try:
        from app.config import Settings

        s = Settings(_env_file=env_file if env_file.exists() else None)
    except Exception:
        return False
    return bool(s.whatsapp_enabled and s.whatsapp_web_bridge)


def render(template: str, values: Values, *, xml: bool) -> str:
    out = template
    for key, value in values.mapping().items():
        out = out.replace("{{" + key + "}}", escape(value) if xml else value)
    if "{{" in out:
        start = out.index("{{")
        raise ValueError(f"unfilled placeholder near: {out[start:start + 30]!r}")
    return out


def render_target(target: str, values: Values, *, tunnel: bool = True,
                  bridge: bool = False) -> dict[str, str]:
    """File name -> rendered content for 'macos' or 'linux'. Plists are validated."""
    files = LAUNCHD_FILES if target == "macos" else SYSTEMD_FILES
    folder = DEPLOY / ("launchd" if target == "macos" else "systemd")
    out: dict[str, str] = {}
    for kind, name in files.items():
        if (kind == "tunnel" and not tunnel) or (kind == "bridge" and not bridge):
            continue
        text = render((folder / name).read_text(encoding="utf-8"), values,
                      xml=target == "macos")
        if target == "macos":
            plistlib.loads(text.encode("utf-8"))   # raises on invalid XML / plist
        out[name] = text
    return out


def _run(cmd: list[str], out: TextIO, *, check: bool = True) -> int:
    out.write("$ " + " ".join(cmd) + "\n")
    res = subprocess.run(cmd, check=False)
    if check and res.returncode != 0:
        raise SystemExit(f"command failed ({res.returncode}): {' '.join(cmd)}")
    return res.returncode


def install_macos(values: Values, *, tunnel: bool, out: TextIO, bridge: bool = False) -> None:
    agents = Path.home() / "Library" / "LaunchAgents"
    agents.mkdir(parents=True, exist_ok=True)
    values.log_dir.mkdir(parents=True, exist_ok=True)
    domain = f"gui/{os.getuid()}"
    for name, text in render_target("macos", values, tunnel=tunnel, bridge=bridge).items():
        dest = agents / name
        label = name.removesuffix(".plist")
        _run(["launchctl", "bootout", f"{domain}/{label}"], out, check=False)
        dest.write_text(text, encoding="utf-8")
        out.write(f"Wrote {dest}\n")
        _run(["launchctl", "bootstrap", domain, str(dest)], out)
    out.write("Installed. Status: launchctl list | grep kitchenbot\n")


def uninstall_macos(out: TextIO) -> None:
    agents = Path.home() / "Library" / "LaunchAgents"
    domain = f"gui/{os.getuid()}"
    for name in LAUNCHD_FILES.values():
        label = name.removesuffix(".plist")
        _run(["launchctl", "bootout", f"{domain}/{label}"], out, check=False)
        path = agents / name
        if path.exists():
            path.unlink()
            out.write(f"Removed {path}\n")


def install_linux(values: Values, *, tunnel: bool, out: TextIO, bridge: bool = False) -> None:
    rendered = render_target("linux", values, tunnel=tunnel, bridge=bridge)
    staging = ROOT / "deploy" / "out" / "linux"
    staging.mkdir(parents=True, exist_ok=True)
    values.log_dir.mkdir(parents=True, exist_ok=True)
    for name, text in rendered.items():
        (staging / name).write_text(text, encoding="utf-8")
    names = list(rendered)
    cmds = [["install", "-m", "644", *[str(staging / n) for n in names], "/etc/systemd/system/"],
            ["systemctl", "daemon-reload"],
            ["systemctl", "enable", "--now", *names]]
    if os.geteuid() != 0:
        out.write(f"Rendered units in {staging}. Run these with sudo:\n")
        for cmd in cmds:
            out.write("  sudo " + " ".join(cmd) + "\n")
        return
    for cmd in cmds:
        _run(cmd, out)


def uninstall_linux(out: TextIO) -> None:
    names = list(SYSTEMD_FILES.values())
    cmds = [*[["systemctl", "disable", "--now", n] for n in names],
            ["rm", "-f", *[f"/etc/systemd/system/{n}" for n in names]],
            ["systemctl", "daemon-reload"]]
    for cmd in cmds:
        if os.geteuid() != 0:
            out.write("  sudo " + " ".join(cmd) + "\n")
        else:
            _run(cmd, out, check=False)


def main(argv: Sequence[str] | None = None, out: TextIO = sys.stdout) -> int:
    parser = argparse.ArgumentParser(prog="python -m scripts.autostart",
                                     description=__doc__.split("\n")[0])
    parser.add_argument("action", choices=["install", "uninstall", "render"])
    parser.add_argument("--target", choices=["macos", "linux"], default=None,
                        help="default: this computer's system")
    parser.add_argument("--out", default="deploy/out", help="folder for `render`")
    parser.add_argument("--no-tunnel", action="store_true", help="only the app, no tunnel")
    parser.add_argument("--tunnel-config", default=None,
                        help="cloudflared config (default deploy/cloudflared/config.yml)")
    bridge_flag = parser.add_mutually_exclusive_group()
    bridge_flag.add_argument("--bridge", dest="bridge", action="store_true", default=None,
                             help="also run the WhatsApp web bridge (default: from .env)")
    bridge_flag.add_argument("--no-bridge", dest="bridge", action="store_false")
    args = parser.parse_args(argv)

    target = args.target or ("macos" if sys.platform == "darwin" else
                             "linux" if sys.platform.startswith("linux") else None)
    if target is None:
        out.write("On Windows use: powershell -ExecutionPolicy Bypass -File "
                  "deploy\\windows\\install-tasks.ps1\n")
        return 2
    values = default_values(tunnel_config=args.tunnel_config)
    tunnel = not args.no_tunnel
    bridge = bridge_wanted() if args.bridge is None else args.bridge
    if bridge and args.action == "install" and not shutil.which("node") \
            and not Path(values.node).exists():
        out.write("Node.js not found: the WhatsApp bridge needs Node.js 20 or newer "
                  "(docs/WHATSAPP_WEB_BRIDGE.md). Installing without the bridge.\n")
        bridge = False
    if args.action == "install" and tunnel and not Path(values.tunnel_config).exists():
        out.write(f"Tunnel config {values.tunnel_config} not found: installing the app only.\n"
                  "Create it (docs/DEPLOYMENT.md, Cloudflare Tunnel) and run this again.\n")
        tunnel = False

    if args.action == "render":
        dest = Path(args.out)
        dest.mkdir(parents=True, exist_ok=True)
        for name, text in render_target(target, values, tunnel=tunnel,
                                        bridge=bridge).items():
            (dest / name).write_text(text, encoding="utf-8")
            out.write(f"Wrote {dest / name}\n")
        return 0
    if args.action == "install":
        (install_macos if target == "macos" else install_linux)(values, tunnel=tunnel, out=out,
                                                                bridge=bridge)
    else:
        uninstall_macos(out) if target == "macos" else uninstall_linux(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
