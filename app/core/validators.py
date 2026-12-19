"""Parsing and validation of customer input (phone, name, address, numbers)."""
from __future__ import annotations

import re
import unicodedata

_PHONE_RE = re.compile(r"^9[678]\d{8}$")
_NAME_EXTRA = set(" .'-")

NUMBER_WORDS: dict[str, int] = {
    "one": 1, "ek": 1, "euta": 1, "eta": 1, "single": 1, "a": 1, "an": 1,
    "two": 2, "dui": 2, "duita": 2, "duta": 2, "double": 2,
    "three": 3, "tin": 3, "teen": 3, "tinta": 3,
    "four": 4, "char": 4, "chaar": 4, "charta": 4,
    "five": 5, "panch": 5, "paanch": 5, "panchta": 5,
    "six": 6, "chha": 6, "chhata": 6,
    "seven": 7, "saat": 7, "sat": 7,
    "eight": 8, "aath": 8, "ath": 8,
    "nine": 9, "nau": 9,
    "ten": 10, "das": 10, "dus": 10,
}
_UNIT_WORDS = {"plate", "plates", "pcs", "pc", "piece", "pieces", "ota", "wota", "ta", "wata",
               "x", "nos", "no", "glass", "glasses", "bottle", "bottles", "set", "sets", "cup",
               "cups"}
_QTY_RE = re.compile(r"^(?:x\s*)?(\d{1,2})\s*(?:x)?$")
_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def _strip_controls(text: str) -> str:
    return "".join(" " if unicodedata.category(ch) in ("Cc", "Cf") else ch for ch in text)


def _collapse(text: str) -> str:
    return " ".join(text.split())


def normalize_np_phone(text: str) -> str | None:
    """Accept +977/977/00977/0 prefixes, spaces and dashes; return '9[678]XXXXXXXX' or None."""
    if not text:
        return None
    digits = re.sub(r"[\s\-().]", "", text.translate(_DEVANAGARI_DIGITS))
    if digits.startswith("+"):
        digits = digits[1:]
    if not digits.isdigit():
        return None
    for prefix in ("00977", "977"):
        if digits.startswith(prefix) and len(digits) == len(prefix) + 10:
            digits = digits[len(prefix):]
            break
    if digits.startswith("0") and len(digits) == 11:
        digits = digits[1:]
    return digits if _PHONE_RE.match(digits) else None


def phone_from_wa_id(wa_id: str) -> str | None:
    """WhatsApp ids are E.164 without '+'; only Nepali numbers (977...) are used."""
    if not wa_id or not wa_id.startswith("977"):
        return None
    return normalize_np_phone(wa_id)


def clean_name(text: str) -> str | None:
    """2..60 chars of letters, spaces and . ' - ; first letter of each word upper-cased."""
    if not text:
        return None
    name = _collapse(_strip_controls(text)).strip(" .-'")
    if not 2 <= len(name) <= 60:
        return None
    if not all(ch.isalpha() or ch in _NAME_EXTRA or unicodedata.category(ch).startswith("M")
               for ch in name):
        return None
    if sum(ch.isalpha() for ch in name) < 2:
        return None
    return " ".join(w[:1].upper() + w[1:] for w in name.split())


def clean_address(text: str) -> str | None:
    """8..300 chars, control characters stripped, whitespace collapsed."""
    if not text:
        return None
    addr = _collapse(_strip_controls(text.replace("\n", ", ")))
    addr = re.sub(r"(,\s*)+", ", ", addr).strip(" ,")
    if not 8 <= len(addr) <= 300:
        return None
    if sum(ch.isalnum() for ch in addr) < 5:
        return None
    return addr


def parse_quantity(text: str) -> int | None:
    """'2', 'two', 'dui', '2 plate', 'x2' -> 2. Only 1..20, else None."""
    if not text:
        return None
    t = text.strip().lower().translate(_DEVANAGARI_DIGITS)
    t = re.sub(r"[!.?,]+$", "", t).strip()
    words = t.split()
    while len(words) > 1 and words[-1] in _UNIT_WORDS:
        words.pop()
    t = " ".join(words)
    m = _QTY_RE.match(t)
    if m:
        n = int(m.group(1))
    elif t in NUMBER_WORDS and t not in ("a", "an"):
        n = NUMBER_WORDS[t]
    else:
        return None
    return n if 1 <= n <= 20 else None


def parse_option_index(text: str, n_options: int) -> int | None:
    """'1'..'10' -> 0-based index when within the number of options shown."""
    if not text or n_options <= 0:
        return None
    t = text.strip().rstrip(".").translate(_DEVANAGARI_DIGITS)
    if not t.isdigit():
        return None
    n = int(t)
    return n - 1 if 1 <= n <= min(n_options, 10) else None


def mask_phone(phone: str) -> str:
    """98******12 (keeps first two and last two digits)."""
    if not phone:
        return ""
    if len(phone) <= 4:
        return "*" * len(phone)
    return phone[:2] + "*" * (len(phone) - 4) + phone[-2:]


def clean_note(text: str, limit: int = 200) -> str | None:
    """Free-text order note: control characters stripped, 1..limit chars (cut if longer)."""
    if not text:
        return None
    note = _collapse(_strip_controls(text))
    if not note:
        return None
    return note[:limit]
