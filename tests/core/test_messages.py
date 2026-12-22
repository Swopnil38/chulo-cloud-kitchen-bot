"""data/messages.yaml: the owner-editable wording and its checks."""
from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from app.core import messages
from app.core.messages import SPEC, Messages, MessagesError, validate

ROOT = Path(__file__).resolve().parents[2]


def _shipped() -> dict:
    return yaml.safe_load(messages.DEFAULT_FILE.read_text(encoding="utf-8"))


def test_shipped_file_is_valid_and_complete() -> None:
    texts, problems = validate(_shipped())
    assert problems == []
    assert set(texts) == set(SPEC)


def test_every_key_used_in_code_exists() -> None:
    used: set[str] = set()
    for path in (ROOT / "app").rglob("*.py"):
        src = path.read_text(encoding="utf-8")
        used |= set(re.findall(r"\bt\(\s*[\"']([a-z_]+)[\"']", src))
    used |= {f"method_{m}" for m in ("cod", "esewa", "khalti", "fonepay")}
    used |= {f"status_{s}" for s in ("confirmed", "preparing", "ready", "out_for_delivery",
                                     "delivered")}
    assert used, "no t('...') calls found"
    assert sorted(used - set(SPEC)) == []


@pytest.mark.parametrize(("change", "error"), [
    ({"hello": None}, "hello: must be a non-empty text"),
    ({"surprise": "hi"}, "surprise: unknown key"),
    ({"welcome": "Welcome to {shop}"}, "unknown placeholder {shop}"),
    ({"welcome": "Welcome to {kitchen.__class__}"}, "plain {name} placeholders"),
    ({"total": "Total {amount:>10}"}, "plain {name} placeholders"),
    ({"opt_menu": "Show me the whole menu please"}, "button labels allow 20"),
])
def test_mistakes_are_reported(change: dict, error: str) -> None:
    raw = _shipped()
    for key, value in change.items():
        if value is None:
            raw.pop(key)
            error = f"{key}: missing"
        else:
            raw[key] = value
    _texts, problems = validate(raw)
    assert any(error in p for p in problems), problems


def test_load_errors_name_the_file(tmp_path: Path) -> None:
    with pytest.raises(MessagesError, match="file not found"):
        Messages.load(tmp_path / "nope.yaml")
    bad = tmp_path / "bad.yaml"
    bad.write_text("hello: [unclosed\n", encoding="utf-8")
    with pytest.raises(MessagesError, match="not valid YAML"):
        Messages.load(bad)


def test_owner_edit_changes_the_reply(tmp_path: Path) -> None:
    raw = _shipped()
    raw["hello"] = "Jojolapa 🙏"
    path = tmp_path / "messages.yaml"
    path.write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")
    before = messages.current()
    try:
        messages.install(Messages.load(path))
        assert messages.t("hello") == "Jojolapa 🙏"
    finally:
        messages.install(before)


def test_placeholders_filled() -> None:
    assert messages.t("added", qty=2, item="Veg Momo") == "✅ Added 2 × Veg Momo."


def test_seed_check_messages(settings, tmp_path: Path) -> None:
    import io

    from scripts import seed

    out = io.StringIO()
    assert seed.main(["--check-messages"], settings=settings, out=out) == 0
    assert "OK" in out.getvalue()
    bad = tmp_path / "m.yaml"
    bad.write_text("hello: hi\n", encoding="utf-8")
    out = io.StringIO()
    s = settings.model_copy(update={"messages_file": str(bad)})
    assert seed.main(["--check-messages"], settings=s, out=out) == 1
    assert "welcome: missing" in out.getvalue()
