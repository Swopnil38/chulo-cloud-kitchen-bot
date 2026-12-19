"""Start the web app with uvicorn using APP_HOST / APP_PORT from `.env` (always one worker).

    python -m scripts.serve [--host 0.0.0.0] [--port 8000] [--reload]

Used by `make run`, scripts/run.sh, scripts/run.ps1 and the auto-start services.
"""
from __future__ import annotations

import argparse
import os
from collections.abc import Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def uvicorn_options(host: str, port: int, *, reload: bool = False) -> dict[str, object]:
    """Keyword arguments for uvicorn.run. One worker always: locks are in-process."""
    return {
        "host": host,
        "port": port,
        "workers": 1,
        "reload": reload,
        "proxy_headers": True,
        "forwarded_allow_ips": "127.0.0.1",
        "log_level": "info",
    }


def main(argv: Sequence[str] | None = None) -> int:
    os.chdir(ROOT)   # relative paths in .env (data/...) are relative to the project folder
    from app.config import get_settings

    settings = get_settings()
    parser = argparse.ArgumentParser(prog="python -m scripts.serve", description=__doc__.split(
        "\n")[0])
    parser.add_argument("--host", default=settings.app_host)
    parser.add_argument("--port", type=int, default=settings.app_port)
    parser.add_argument("--reload", action="store_true", help="auto-reload on code changes (dev)")
    args = parser.parse_args(argv)

    import uvicorn

    uvicorn.run("app.main:app", **uvicorn_options(args.host, args.port, reload=args.reload))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
