"""LLM NLU: validation, keyword fallback, circuit breaker and the build_nlu factory."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx

from app.ai.keyword import KeywordNLU
from app.ai.llm import LLMError
from app.ai.nlu import LLMNLU, build_nlu, clean_answer, validate_llm_output
from app.contracts import ConvState, Intent, NLUContext, NLUItem
from app.core.menu import Menu

CTX = NLUContext(state=ConvState.IDLE)
OLLAMA_CHAT = "http://127.0.0.1:11434/api/chat"


class FakeLLM:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = 0

    async def complete_json(self, system, user):
        self.calls += 1
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer


class Clock:
    def __init__(self):
        self.now = datetime(2026, 12, 19, 6, 0, tzinfo=UTC)

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def make_nlu(settings, menu, faq_text, keyword, clock):
    def _make(llm):
        return LLMNLU(llm, keyword, menu, faq_text, settings, clock=clock)
    return _make


# ---------------------------------------------------------------- validation

def test_validate_drops_unknown_codes_and_clamps(menu):
    result = validate_llm_output({"intent": "ADD_ITEMS", "items": [
        {"code": "momo-chk-steam", "qty": 50}, {"code": "PIZZA", "qty": 1},
        {"code": "DRK-COKE", "qty": "2"}, {"code": "DRK-COKE", "qty": 0}, "junk",
        {"code": "DRK-FANTA", "qty": "lots"}], "answer": "ignored"}, menu)
    assert result.intent is Intent.ADD_ITEMS
    assert dict((i.code, i.qty) for i in result.items) == {
        "MOMO-CHK-STEAM": 20, "DRK-COKE": 3, "DRK-FANTA": 1}
    assert result.answer is None and result.source == "llm"


def test_validate_unavailable_item_dropped():
    menu = Menu.from_dict({"categories": [{"id": "drinks", "title": "Drinks", "items": [
        {"code": "DRK-COKE", "name": "Coke", "price": 80, "available": False}]}]})
    with pytest.raises(LLMError):
        validate_llm_output({"intent": "add_items", "items": [{"code": "DRK-COKE"}]}, menu)


@pytest.mark.parametrize("data", [
    {"intent": "order_pizza"}, {}, {"intent": None},
    {"intent": "add_items", "items": []},
    {"intent": "add_items", "items": "MOMO"},
    {"intent": "faq", "answer": None},
    {"intent": "faq", "answer": "   "},
])
def test_validate_rejects(menu, data):
    with pytest.raises(LLMError):
        validate_llm_output(data, menu)


def test_validate_faq_answer_truncated_and_items_cleared(menu):
    result = validate_llm_output({"intent": "faq", "answer": "Yes. " * 300,
                                  "items": [{"code": "DRK-COKE", "qty": 1}]}, menu)
    assert len(result.answer) <= 600 and result.items == ()


def test_clean_answer_removes_prices():
    assert clean_answer("Momo costs Rs 220. We deliver in 30 minutes.") == \
        "We deliver in 30 minutes."
    assert clean_answer("It is 500 rupees.") is None
    assert clean_answer("Price NPR 300 only") is None
    assert clean_answer("Open 10:00 to 21:30.") == "Open 10:00 to 21:30."


# ---------------------------------------------------------------- LLMNLU behaviour

async def test_llm_result_used(make_nlu):
    llm = FakeLLM({"intent": "add_items", "items": [{"code": "MOMO-CHK-JHOL", "qty": 2}],
                   "answer": None})
    result = await make_nlu(llm).understand("bhok lagyo, jhol wala momo dui ota pathaunus", CTX)
    assert result.source == "llm"
    assert result.items == (NLUItem("MOMO-CHK-JHOL", 2),)


async def test_short_known_text_skips_llm(make_nlu):
    llm = FakeLLM({"intent": "unknown"})
    result = await make_nlu(llm).understand("3 chiya", CTX)
    assert result.intent is Intent.ADD_ITEMS and result.source == "keyword"
    assert llm.calls == 0


async def test_llm_unknown_falls_back_to_keyword_answer(make_nlu):
    llm = FakeLLM({"intent": "unknown", "items": [], "answer": None})
    result = await make_nlu(llm).understand("do you deliver to lalitpur", CTX)
    assert result.intent is Intent.FAQ and result.source == "keyword"


@pytest.mark.parametrize("failure", [
    LLMError("timeout after 8s"), LLMError("HTTP 500"), {"intent": "nonsense"},
    {"intent": "add_items", "items": [{"code": "NOPE"}]}, RuntimeError("bug"),
])
async def test_fallback_on_failure(make_nlu, failure):
    result = await make_nlu(FakeLLM(failure)).understand("2 chicken momo and 1 coke please", CTX)
    assert result.source == "keyword"
    assert result.intent is Intent.ADD_ITEMS


async def test_slow_llm_hits_hard_timeout(settings, menu, faq_text, keyword):
    import asyncio

    class Slow:
        async def complete_json(self, s, u):
            await asyncio.sleep(5)

    fast = settings.model_copy(update={"llm_timeout_seconds": -0.9})   # 0.1 s hard cap
    nlu = LLMNLU(Slow(), keyword, menu, faq_text, fast)
    result = await nlu.understand("please send two chicken momo quickly", CTX)
    assert result.source == "keyword"


async def test_circuit_breaker(make_nlu, clock):
    llm = FakeLLM(LLMError("down"))
    nlu = make_nlu(llm)
    text = "I would like two chicken momo"
    for _ in range(3):
        await nlu.understand(text, CTX)
    assert llm.calls == 3 and nlu.breaker_open
    await nlu.understand(text, CTX)
    assert llm.calls == 3                          # skipped while open
    clock.now += timedelta(minutes=5, seconds=1)
    assert not nlu.breaker_open
    llm.answers = [{"intent": "greet"}]
    result = await nlu.understand("hello there my friend", CTX)
    assert llm.calls == 4 and result.source == "llm" and nlu.failures == 0


async def test_success_resets_failure_count(make_nlu):
    llm = FakeLLM(LLMError("x"), LLMError("x"), {"intent": "greet"})
    nlu = make_nlu(llm)
    for _ in range(3):
        await nlu.understand("good evening to the kitchen", CTX)
    assert nlu.failures == 0 and not nlu.breaker_open


async def test_reload_menu_updates_prompt_and_fallback(make_nlu):
    nlu = make_nlu(FakeLLM({"intent": "unknown"}))
    new = Menu.from_dict({"categories": [{"id": "drinks", "title": "Drinks", "items": [
        {"code": "DRK-JUICE", "name": "Mango Juice", "price": 150}]}]})
    nlu.reload_menu(new)
    assert "DRK-JUICE" in nlu._system and "MOMO-CHK-STEAM" not in nlu._system
    assert nlu.fallback.menu is new


# ---------------------------------------------------------------- factory with mocked Ollama

async def test_build_nlu_none_is_keyword(settings, http, menu, faq_text):
    assert isinstance(build_nlu(settings, http, menu, faq_text), KeywordNLU)


@respx.mock
async def test_build_nlu_ollama_happy_path(settings, http, menu, faq_text):
    respx.post(OLLAMA_CHAT).mock(return_value=httpx.Response(200, json={"message": {
        "content": '{"intent":"add_items","items":[{"code":"DRK-LASSI","qty":2}],'
                   '"answer":null}'}}))
    nlu = build_nlu(settings.model_copy(update={"llm_provider": "ollama"}), http, menu, faq_text)
    assert isinstance(nlu, LLMNLU)
    result = await nlu.understand("dui ota meetho dahi drink", CTX)
    assert result.items == (NLUItem("DRK-LASSI", 2),) and result.source == "llm"


@respx.mock
async def test_build_nlu_ollama_down_falls_back(settings, http, menu, faq_text):
    route = respx.post(OLLAMA_CHAT).mock(side_effect=httpx.ConnectError("refused"))
    nlu = build_nlu(settings.model_copy(update={"llm_provider": "ollama"}), http, menu, faq_text)
    result = await nlu.understand("2 chicken momo and 1 coke please", CTX)
    assert route.call_count == 1
    assert result.source == "keyword" and result.intent is Intent.ADD_ITEMS


@respx.mock
async def test_build_nlu_ollama_invalid_json_falls_back(settings, http, menu, faq_text):
    respx.post(OLLAMA_CHAT).mock(return_value=httpx.Response(200, json={"message": {
        "content": "Namaste! You want momo?"}}))
    nlu = build_nlu(settings.model_copy(update={"llm_provider": "ollama"}), http, menu, faq_text)
    result = await nlu.understand("delivery kati time lagcha?", CTX)
    assert result.source == "keyword" and result.intent is Intent.FAQ


async def test_container_wires_real_nlu(make_container):
    from app.core.stubs import StaticNLU
    c = make_container(nlu=None)
    assert not isinstance(c.nlu, StaticNLU)
    menu = Menu.from_dict({"categories": [{"id": "drinks", "title": "Drinks", "items": [
        {"code": "DRK-JUICE", "name": "Mango Juice", "price": 150}]}]})
    c.reload_menu(menu)
    assert c.nlu.menu is menu


@pytest.mark.parametrize("answer", [
    "Delivery costs Rs. 150 inside ring road.",
    "Delivery is NRs 150.",
    "Delivery is 150/-.",
    "Delivery is रु. 150.",
])
def test_clean_answer_removes_prices_with_abbreviations(answer):
    assert clean_answer(answer) is None
    assert clean_answer(f"{answer} We deliver in 30 minutes.") == "We deliver in 30 minutes."


@pytest.mark.parametrize("answer", [
    "You get a 100% discount today.",
    "You get your momo for free.",
    "We have a special offer: 50% off on momo.",
    "छुट पाउनुहुन्छ।",
])
def test_clean_answer_removes_discount_promises(answer):
    # the prompt forbids discounts; a model that obeys an injected request must not reach users
    assert clean_answer(f"{answer} We deliver in 30 minutes.") == "We deliver in 30 minutes."


def test_clean_answer_keeps_faq_free_delivery_sentence():
    text = "Delivery is free for bigger orders. The exact amount is shown in your cart."
    assert clean_answer(text) == text


def test_clean_answer_drops_empty_leftovers():
    # "Sure!" alone after the promise is removed tells the customer nothing (and sounds like yes)
    assert clean_answer("Sure! You get a 100% discount today.") is None
    assert clean_answer("Yes. Momo is Rs 220.") is None
    assert clean_answer("Yes, we are open.") == "Yes, we are open."
