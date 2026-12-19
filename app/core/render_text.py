"""Render an OutgoingMessage as plain text (CLI, logs, channel fallbacks)."""
from __future__ import annotations

from app.contracts import OutgoingMessage


def render_plain(msg: OutgoingMessage, *, numbered: bool = True) -> str:
    """Text, then '1. Title - description' per option, then the URL / image lines."""
    parts: list[str] = []
    if msg.header:
        parts.append(msg.header)
    if msg.text:
        parts.append(msg.text)
    if msg.options:
        rows = []
        for i, opt in enumerate(msg.options, start=1):
            bullet = f"{i}." if numbered else "-"
            row = f"{bullet} {opt.title}"
            if opt.description:
                row += f" - {opt.description}"
            rows.append(row)
        parts.append("\n".join(rows))
    if msg.url_button:
        parts.append(f"{msg.url_button.title}: {msg.url_button.url}")
    if msg.image_path:
        parts.append(f"[image: {msg.image_path}]")
    if msg.footer:
        parts.append(msg.footer)
    return "\n".join(parts)
