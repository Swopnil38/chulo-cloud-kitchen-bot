"""Deterministic keyword NLU: English + romanised Nepali, no network, always available."""
from __future__ import annotations

import re
from dataclasses import dataclass

from app.contracts import Intent, NLUContext, NLUItem, NLUResult
from app.core.menu import Menu, MenuItem, normalize
from app.core.validators import NUMBER_WORDS

MAX_QTY = 20
FUZZY_MIN_SCORE = 0.75
MAX_FUZZY_WORDS = 4
_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
# number words that are also common words ("chha" = "is", "sat" = sat down...)
_QTY_WORDS = {w: n for w, n in NUMBER_WORDS.items()
              if w not in {"a", "an", "chha", "sat", "single", "double"}}
_QTY_TOKEN = re.compile(r"^(?:x(\d{1,2})|(\d{1,2})x?)$")

SEPARATORS = {"and", "ra", "with", "plus", "n", "also", "then"}
# "pani" is Nepali for "also" after an item ("coke pani") but is also the word for water
ALSO_OR_WATER = "pani"
_PIECE_SPLIT = re.compile(r"[,;\n]+")
FILLER = {
    "plate", "plates", "pcs", "pc", "piece", "pieces", "ota", "wota", "ta", "wata", "nos",
    "glass", "glasses", "bottle", "bottles", "set", "sets", "cup", "cups", "packet", "pkt",
    "chahiyo", "chaiyo", "chahiyeko", "chaincha", "chahincha", "chainxa", "chahinchha",
    "dinus", "dinu", "dinuhos", "dinuhola", "deu", "dew", "pathaunus", "pathau", "lyaunus",
    "please", "pls", "plz", "i", "want", "would", "like", "to", "give", "me", "get", "need",
    "order", "some", "of", "the", "a", "an", "more", "add", "malai", "hai", "hajur", "ko",
    "lai", "for", "my", "can", "we", "us", "have", "ma", "garnu", "gardinus", "ani", "ok",
}
QUESTION_WORDS = {"how", "what", "when", "where", "which", "why", "who", "do", "does", "is",
                  "are", "can", "kati", "kahile", "kaile", "kasari", "kun", "kina", "ke", "k"}
QUESTION_TAILS = {"ho", "cha", "chha", "hola", "xa", "available"}

GREET = {"hi", "hello", "hey", "hlo", "helo", "hii", "namaste", "namaskar", "good morning",
         "good afternoon", "good evening", "k cha", "ke cha", "sanchai", "howdy"}
MENU = {"menu", "khana", "food", "foods", "dishes", "items", "eat", "hungry", "bhok",
        "ke ke cha", "k k cha", "what do you have", "what you have", "show menu", "khaja"}
CART = {"cart", "basket", "my cart", "my items", "what did i order", "mero cart"}
CHECKOUT = {"checkout", "check out", "place order", "place my order", "confirm order",
            "order confirm", "order garchu", "order garnu", "that is all", "thats all",
            "that s all", "bas", "yeti nai", "done ordering", "pay now"}
STATUS = {"order status", "my order", "mero order", "kaha pugyo", "kata pugyo", "where is my",
          "kahile aaucha", "kaile aaucha", "kahile aucha", "kaile aucha", "track", "late bhayo",
          "not arrived", "not received", "aayena", "ayena"}
HANDOFF = {"staff", "human", "person", "manager", "call me", "talk to", "agent", "real person",
           "phone garnus", "phone garnu", "manche"}
CANCEL = {"cancel", "start over", "reset", "restart", "chahiyena", "chaidaina", "chahidaina",
          "na chahiyo"}
# with a dish named these mean "take it out", never "add it"
NEGATE = CANCEL | {"remove", "delete", "hatau", "hataunus", "hatai dinus", "dont want",
                   "don t want", "do not want", "no more", "not needed"}


def _has(padded: str, phrases: set[str]) -> bool:
    return any(f" {p} " in padded for p in phrases)


def _qty(token: str) -> int | None:
    m = _QTY_TOKEN.match(token)
    if m:
        n = int(m.group(1) or m.group(2))
    elif token in _QTY_WORDS:
        n = _QTY_WORDS[token]
    else:
        return None
    return n if 1 <= n <= MAX_QTY else None


@dataclass
class _Segment:
    qty: int | None
    words: list[str]


@dataclass(frozen=True, slots=True)
class FaqSection:
    title: str
    keywords: tuple[str, ...]
    answer: str


def parse_faq(faq_text: str) -> list[FaqSection]:
    """`## Title` / `keywords: a, b` / answer lines -> sections."""
    sections: list[FaqSection] = []
    title: str | None = None
    keywords: list[str] = []
    answer: list[str] = []

    def close() -> None:
        if title is not None and answer:
            kws = keywords or [normalize(title)]
            sections.append(FaqSection(title, tuple(k for k in kws if k),
                                       " ".join(" ".join(answer).split())))

    for line in (faq_text or "").splitlines():
        stripped = line.strip()
        if stripped.startswith("## "):
            close()
            title, keywords, answer = stripped[3:].strip(), [], []
        elif title is None:
            continue
        elif stripped.lower().startswith("keywords:"):
            keywords = [normalize(k) for k in stripped.split(":", 1)[1].split(",")]
        elif stripped:
            answer.append(stripped)
    close()
    return sections


class KeywordNLU:
    """NLU from aliases in menu.yaml, keyword lists and FAQ keyword sections."""

    def __init__(self, menu: Menu, faq_text: str) -> None:
        self.faq = parse_faq(faq_text)
        self.reload_menu(menu)

    def reload_menu(self, menu: Menu) -> None:
        self.menu = menu
        index: dict[str, MenuItem] = {}
        for item in menu.all_items():
            if not item.available:
                continue
            for phrase in (normalize(item.name), normalize(item.code), *item.aliases):
                if phrase and phrase not in index:
                    index[phrase] = item
        self._index = index
        self._max_words = max((len(p.split()) for p in index), default=1)
        self._category_words: set[str] = set()
        for cat in menu.available_categories():
            self._category_words.add(normalize(cat.id.replace("_", " ")))
            self._category_words.update(w for w in normalize(cat.title).split() if len(w) > 2)

    # ---------------------------------------------------------------- items
    def _segments(self, norm: str) -> list[_Segment]:
        segments: list[_Segment] = []
        cur = _Segment(None, [])

        def close() -> None:
            nonlocal cur
            if cur.words or cur.qty is not None:
                segments.append(cur)
            cur = _Segment(None, [])

        for tok in norm.split():
            if tok in SEPARATORS or (tok == ALSO_OR_WATER and cur.words):
                close()
                continue
            q = _qty(tok)
            if q is not None:
                if tok.startswith("x") and cur.words:
                    cur.qty = q               # "momo x2"
                    close()
                elif cur.words:
                    close()
                    cur.qty = q
                else:
                    cur.qty = q
                continue
            if tok in FILLER:
                continue
            cur.words.append(tok)
        close()
        # a trailing quantity ("chicken momo 2 plate") belongs to the previous segment
        merged: list[_Segment] = []
        for seg in segments:
            if not seg.words:
                if merged and merged[-1].qty is None and seg.qty is not None:
                    merged[-1].qty = seg.qty
                continue
            merged.append(seg)
        return merged

    def _match_segment(self, words: list[str]) -> list[MenuItem]:
        found: list[MenuItem] = []
        i = 0
        while i < len(words):
            hit = None
            for size in range(min(self._max_words, len(words) - i), 0, -1):
                item = self._index.get(" ".join(words[i:i + size]))
                if item is not None:
                    hit = (item, size)
                    break
            if hit:
                found.append(hit[0])
                i += hit[1]
            else:
                i += 1
        if found or not words or len(words) > MAX_FUZZY_WORDS:
            return found
        best = self.menu.search(" ".join(words), limit=2)
        if best and best[0][1] >= FUZZY_MIN_SCORE:
            if len(best) == 1 or best[0][1] - best[1][1] > 0.02:
                return [best[0][0]]
        return []

    def extract_items(self, text: str) -> tuple[list[NLUItem], bool]:
        """Items with quantities, and whether any quantity was given explicitly."""
        totals: dict[str, int] = {}
        explicit = False
        # commas/new lines end an item, so "chicken momo 2, coke 3" keeps each quantity
        segments = [seg for piece in _PIECE_SPLIT.split(text.translate(_DEVANAGARI_DIGITS))
                    for seg in self._segments(normalize(piece))]
        for seg in segments:
            items = self._match_segment(seg.words)
            for n, item in enumerate(items):
                qty = seg.qty if (n == 0 and seg.qty) else 1
                explicit = explicit or (n == 0 and seg.qty is not None)
                totals[item.code] = min(totals.get(item.code, 0) + qty, MAX_QTY)
        return [NLUItem(code=c, qty=q) for c, q in totals.items()], explicit

    # ---------------------------------------------------------------- faq
    def faq_answer(self, padded: str) -> str | None:
        best: tuple[int, FaqSection] | None = None
        for sec in self.faq:
            score = sum(len(k.split()) for k in sec.keywords if f" {k} " in padded)
            if score and (best is None or score > best[0]):
                best = (score, sec)
        return best[1].answer if best else None

    # ---------------------------------------------------------------- main
    @staticmethod
    def is_question(text: str, words: list[str]) -> bool:
        if "?" in text:
            return True
        return bool(words) and (words[0] in QUESTION_WORDS or words[-1] in QUESTION_TAILS)

    async def understand(self, text: str, ctx: NLUContext) -> NLUResult:
        return self.understand_sync(text)

    def understand_sync(self, text: str) -> NLUResult:
        norm = normalize((text or "").translate(_DEVANAGARI_DIGITS))
        if not norm:
            return NLUResult(intent=Intent.UNKNOWN, source="keyword")
        padded = f" {norm} "
        words = norm.split()
        question = self.is_question(text, words)

        items, explicit = self.extract_items(text)
        if items and _has(padded, NEGATE):
            # "cancel chicken momo", "chiya chahiyena": show the cart so they can edit it
            return NLUResult(intent=Intent.VIEW_CART, source="keyword")
        if items and (not question or explicit):
            return NLUResult(intent=Intent.ADD_ITEMS, items=tuple(items), source="keyword")

        def result(intent: Intent, answer: str | None = None) -> NLUResult:
            return NLUResult(intent=intent, answer=answer, source="keyword")

        faq = self.faq_answer(padded)
        if _has(padded, HANDOFF):
            return result(Intent.HANDOFF)
        if _has(padded, CANCEL):
            if question and faq:
                return result(Intent.FAQ, faq)
            return result(Intent.CANCEL)
        # checkout first: "place my order" contains the status phrase "my order"
        if _has(padded, CHECKOUT):
            return result(Intent.CHECKOUT)
        if _has(padded, STATUS):
            return result(Intent.ORDER_STATUS)
        if _has(padded, CART):
            return result(Intent.VIEW_CART)
        if faq:
            return result(Intent.FAQ, faq)
        if items or _has(padded, MENU) or _has(padded, self._category_words):
            return result(Intent.SHOW_MENU)
        if _has(padded, GREET):
            return result(Intent.GREET)
        return result(Intent.UNKNOWN)
