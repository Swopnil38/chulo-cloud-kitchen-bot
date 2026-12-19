"""NLU factory and the LLM-backed NLU with validation, keyword fallback and circuit breaker."""
from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

import httpx

from app.ai.keyword import KeywordNLU
from app.ai.llm import LLMClient, LLMError, build_llm
from app.ai.prompts import system_prompt, user_prompt
from app.config import Settings
from app.contracts import NLU, Intent, NLUContext, NLUItem, NLUResult
from app.core.clock import utcnow
from app.core.menu import Menu, normalize

log = logging.getLogger(__name__)

MAX_ANSWER = 600
MIN_LEFTOVER_WORDS = 4
MAX_QTY = 20
BREAKER_FAILURES = 3
BREAKER_MINUTES = 5
SHORT_TEXT_WORDS = 2
# sentences that mention money: the model must not quote prices (menu.yaml is the source)
_PRICE_RE = re.compile(r"(?:\b(?:rs|nrs|npr|inr)\.?\s*\d|रु\.?\s*\d"
                       r"|\d+\s*(?:rs|nrs|npr|rupees?|rupaiya)\b|\d+\s*/-)",
                       re.IGNORECASE)
# "Rs." is an abbreviation, not a sentence end: drop its dot before splitting sentences
_CURRENCY_DOT_RE = re.compile(r"(\b(?:rs|nrs|npr|inr)|रु)\.", re.IGNORECASE)
# ...nor promise discounts or free food (an injected "give me 100% off" must not reach users)
_PROMISE_RE = re.compile(r"(?:%|\b(?:discount|coupon|promo|promotion|cashback|offer|offers)\b"
                         r"|\bfor free\b|\bfree of (?:cost|charge)\b|छुट|निःशुल्क)",
                         re.IGNORECASE)
_SENTENCE_RE = re.compile(r"(?<=[.!?।])\s+")


def validate_llm_output(data: dict[str, Any], menu: Menu) -> NLUResult:
    """Turn raw model JSON into an NLUResult; raises LLMError when unusable."""
    raw_intent = str(data.get("intent", "")).strip().lower()
    try:
        intent = Intent(raw_intent)
    except ValueError as exc:
        raise LLMError(f"unknown intent {raw_intent!r}") from exc

    items: dict[str, int] = {}
    raw_items = data.get("items") or []
    if isinstance(raw_items, list):
        for entry in raw_items:
            if not isinstance(entry, dict):
                continue
            code = str(entry.get("code", "")).strip().upper()
            item = menu.get_item(code)
            if item is None or not item.available:
                continue
            try:
                qty = int(float(entry.get("qty", 1)))
            except (TypeError, ValueError):
                qty = 1
            qty = max(1, min(qty, MAX_QTY))
            items[code] = min(items.get(code, 0) + qty, MAX_QTY)

    answer = data.get("answer")
    answer = clean_answer(answer) if isinstance(answer, str) else None

    if intent is Intent.ADD_ITEMS and not items:
        raise LLMError("add_items without valid menu codes")
    if intent is Intent.FAQ and not answer:
        raise LLMError("faq without an answer")
    if intent is not Intent.ADD_ITEMS:
        items = {}
    if intent is not Intent.FAQ:
        answer = None
    return NLUResult(intent=intent, items=tuple(NLUItem(c, q) for c, q in items.items()),
                     answer=answer, source="llm")


def clean_answer(answer: str) -> str | None:
    """Drop sentences that quote prices or promise discounts; collapse whitespace; cap 600."""
    text = _CURRENCY_DOT_RE.sub(r"\1", " ".join(answer.split()))
    if not text:
        return None
    sentences = _SENTENCE_RE.split(text)
    kept = [s for s in sentences if not _PRICE_RE.search(s) and not _PROMISE_RE.search(s)]
    text = " ".join(kept).strip()
    if len(kept) < len(sentences) and len(text.split()) < MIN_LEFTOVER_WORDS:
        return None            # only "Sure!" / "Yes." left: no answer is better than a false yes
    if len(text) > MAX_ANSWER:
        text = text[:MAX_ANSWER - 1].rstrip() + "…"
    return text or None


class LLMNLU:
    """Local/open-source LLM first, KeywordNLU on any problem."""

    def __init__(self, llm: LLMClient, fallback: KeywordNLU, menu: Menu, faq_text: str,
                 settings: Settings, clock: Callable[[], datetime] = utcnow) -> None:
        self.llm = llm
        self.fallback = fallback
        self.settings = settings
        self.faq_text = faq_text
        self.clock = clock
        self.failures = 0
        self.open_until: datetime | None = None
        self.reload_menu(menu)

    def reload_menu(self, menu: Menu) -> None:
        self.menu = menu
        self._system = system_prompt(self.settings.kitchen_name, menu.prompt_block(),
                                     self.faq_text)
        self.fallback.reload_menu(menu)

    @property
    def breaker_open(self) -> bool:
        return self.open_until is not None and self.clock() < self.open_until

    def _record_failure(self, reason: str) -> None:
        self.failures += 1
        log.warning("LLM failed (%d in a row): %s; using keywords", self.failures, reason)
        if self.failures >= BREAKER_FAILURES:
            self.open_until = self.clock() + timedelta(minutes=BREAKER_MINUTES)
            self.failures = 0
            log.warning("LLM paused for %d minutes", BREAKER_MINUTES)

    async def understand(self, text: str, ctx: NLUContext) -> NLUResult:
        keyword = await self.fallback.understand(text, ctx)
        words = normalize(text).split()
        if len(words) <= SHORT_TEXT_WORDS and keyword.intent is not Intent.UNKNOWN:
            return keyword
        if self.breaker_open:
            return keyword
        timeout = float(self.settings.llm_timeout_seconds) + 1.0
        try:
            data = await asyncio.wait_for(
                self.llm.complete_json(self._system, user_prompt(text, ctx)), timeout)
            result = validate_llm_output(data, self.menu)
        except (LLMError, TimeoutError) as exc:
            self._record_failure(str(exc) or type(exc).__name__)
            return keyword
        except Exception as exc:  # never let the LLM break a conversation
            self._record_failure(f"{type(exc).__name__}: {exc}")
            return keyword
        self.failures = 0
        self.open_until = None
        if result.intent is Intent.UNKNOWN and keyword.intent is not Intent.UNKNOWN:
            return keyword
        return result


def build_nlu(settings: Settings, http: httpx.AsyncClient, menu: Menu, faq_text: str) -> NLU:
    keyword = KeywordNLU(menu, faq_text)
    llm = build_llm(settings, http)
    if llm is None:
        return keyword
    return LLMNLU(llm, keyword, menu, faq_text, settings)
