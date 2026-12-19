"""Parsing and validation of customer input (phone, name, address, numbers)."""
from __future__ import annotations


def normalize_np_phone(text: str) -> str | None:
    raise NotImplementedError


def phone_from_wa_id(wa_id: str) -> str | None:
    raise NotImplementedError


def clean_name(text: str) -> str | None:
    raise NotImplementedError


def clean_address(text: str) -> str | None:
    raise NotImplementedError


def parse_quantity(text: str) -> int | None:
    raise NotImplementedError


def parse_option_index(text: str, n_options: int) -> int | None:
    raise NotImplementedError


def mask_phone(phone: str) -> str:
    raise NotImplementedError
