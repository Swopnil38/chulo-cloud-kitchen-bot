"""Create `.env` from `.env.example` if missing and fill in blank secrets with random values.

    python -m scripts.setup_env [--env .env] [--example .env.example]

Only empty values are filled (APP_SECRET_KEY, META_VERIFY_TOKEN, KITCHEN_PASSWORD,
BRIDGE_TOKEN, WEB_ORDER_SECRET); nothing
you have typed is ever changed. Safe to run again.
"""
from __future__ import annotations

import argparse
import re
import secrets
import shutil
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

ROOT = Path(__file__).resolve().parent.parent
GENERATED = {
    "APP_SECRET_KEY": lambda: secrets.token_urlsafe(32),
    "META_VERIFY_TOKEN": lambda: secrets.token_urlsafe(24),
    "KITCHEN_PASSWORD": lambda: secrets.token_urlsafe(9),
    "BRIDGE_TOKEN": lambda: secrets.token_hex(24),
    "WEB_ORDER_SECRET": lambda: secrets.token_urlsafe(32),
}
DATA_DIRS = ("data", "data/orders", "data/tickets", "data/logs")


def fill_blank_secrets(text: str) -> tuple[str, dict[str, str]]:
    """Return the new file text and the values that were generated."""
    made: dict[str, str] = {}
    for key, make in GENERATED.items():
        pattern = re.compile(rf"^{key}=[ \t]*$", re.MULTILINE)
        if pattern.search(text):
            value = make()
            text = pattern.sub(f"{key}={value}", text, count=1)
            made[key] = value
    return text, made


def prepare(env_path: Path, example_path: Path, out: TextIO = sys.stdout) -> dict[str, str]:
    if not env_path.exists():
        if not example_path.exists():
            raise FileNotFoundError(f"{example_path} not found")
        shutil.copyfile(example_path, env_path)
        out.write(f"Created {env_path.name} from {example_path.name}\n")
    else:
        out.write(f"{env_path.name} already exists; only blank secrets are filled\n")
    text = env_path.read_text(encoding="utf-8")
    new_text, made = fill_blank_secrets(text)
    if made:
        env_path.write_text(new_text, encoding="utf-8")
        for key in made:
            out.write(f"Generated {key}\n")
        if "KITCHEN_PASSWORD" in made:
            out.write(f"Kitchen screen login: user 'kitchen', password "
                      f"'{made['KITCHEN_PASSWORD']}' (stored in {env_path.name})\n")
    for d in DATA_DIRS:
        (env_path.parent / d).mkdir(parents=True, exist_ok=True)
    return made


def main(argv: Sequence[str] | None = None, out: TextIO = sys.stdout) -> int:
    parser = argparse.ArgumentParser(prog="python -m scripts.setup_env",
                                     description=__doc__.split("\n")[0])
    parser.add_argument("--env", default=str(ROOT / ".env"))
    parser.add_argument("--example", default=str(ROOT / ".env.example"))
    args = parser.parse_args(argv)
    try:
        prepare(Path(args.env), Path(args.example), out)
    except FileNotFoundError as exc:
        out.write(f"ERROR: {exc}\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
