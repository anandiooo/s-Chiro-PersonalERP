"""Deterministic entity extraction from natural language (Phase 3).

Turning "Catat makan 35 ribu" into ``{amount: 35000, category: "food", ...}`` is
a parsing problem, not a reasoning problem, so it is solved in code (spec RULES
4, 5). That keeps it free, instant, testable and explainable -- and it means the
model is never asked to invent a number it was not given.

Indonesian and English are both supported, since that is how the user talks to
Chiro. When something cannot be extracted the helpers return ``None`` and the
agent asks for clarification rather than guessing (spec 34: do not fabricate).

Spec reference: sections 7.1, 9, 34.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal

# --------------------------------------------------------------------------
# Money
# --------------------------------------------------------------------------

# Multiplier suffixes, longest first so "ribu" wins over "rb".
_MULTIPLIERS: tuple[tuple[str, int], ...] = (
    ("miliar", 1_000_000_000),
    ("milyar", 1_000_000_000),
    ("juta", 1_000_000),
    ("jutaan", 1_000_000),
    ("ribu", 1_000),
    ("ribuan", 1_000),
    ("jt", 1_000_000),
    ("rb", 1_000),
    ("k", 1_000),
    ("m", 1_000_000),
)

_MONEY_PATTERN = re.compile(
    r"(?:rp\.?\s*)?"
    r"(?P<number>\d{1,3}(?:[.,]\d{3})+|\d+(?:[.,]\d+)?)"
    r"(?:\s*(?P<suffix>ribuan|jutaan|miliar|milyar|ribu|juta|jt|rb|k|m))?\b",
    re.IGNORECASE,
)

_CURRENCY_MARKERS = re.compile(r"\b(rp|idr|rupiah)\b", re.IGNORECASE)


def _to_decimal(raw: str, *, has_suffix: bool) -> Decimal:
    """Interpret a matched number using Indonesian number conventions.

    - ``35.000`` -> 35000 (dot is a thousands separator)
    - ``1,5``    -> 1.5   (comma is a decimal separator)
    - ``1.5jt``  -> 1.5   (dot with a multiplier suffix is decimal)
    """
    if "," in raw and "." in raw:
        # "1.234,56" -> Indonesian decimal-with-thousands.
        return Decimal(raw.replace(".", "").replace(",", "."))
    if "," in raw:
        return Decimal(raw.replace(",", "."))
    if "." in raw:
        head, _, tail = raw.partition(".")
        if len(tail) == 3 and len(head) <= 3:
            return Decimal(raw.replace(".", ""))  # thousands grouping
        if len(tail) == 3 and not has_suffix:
            return Decimal(raw.replace(".", ""))
        return Decimal(raw)
    return Decimal(raw)


def parse_money(text: str) -> Decimal | None:
    """Extract the first plausible monetary amount, or ``None``.

    Guardrails against false positives such as "gue punya 3 jam":
    - a multiplier suffix ("35 ribu", "1.5jt") or a currency marker ("Rp") always
      qualifies;
    - a bare integer only qualifies when it has at least three digits, because
      "catat makan 5" is ambiguous and deserves a clarification question.
    """
    if not text:
        return None
    has_currency = bool(_CURRENCY_MARKERS.search(text))

    for match in _MONEY_PATTERN.finditer(text):
        suffix = (match.group("suffix") or "").lower()
        raw = match.group("number")
        if suffix:
            multiplier = next(value for key, value in _MULTIPLIERS if key == suffix)
            amount = _to_decimal(raw, has_suffix=True) * multiplier
        else:
            amount = _to_decimal(raw, has_suffix=False)
            digits = int(amount)
            if not has_currency and digits < 100:
                continue
            if has_currency and digits < 1:
                continue
        if amount <= 0:
            continue
        return Decimal(amount).quantize(Decimal("0.01"))
    return None


# --------------------------------------------------------------------------
# Category
# --------------------------------------------------------------------------

_CATEGORY_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "food",
        (
            "makan", "nasi", "kopi", "cafe", "kafe", "restoran", "restaurant",
            "jajan", "snack", "gorengan", "bakso", "mie", "lunch", "dinner",
            "breakfast", "sarapan", "minum", "kantin", "warteg", "gofood",
        ),
    ),
    (
        "transport",
        (
            "transport", "ojek", "gojek", "grab", "bensin", "bbm", "parkir",
            "tol", "krl", "mrt", "bus", "taksi", "taxi", "tiket", "kereta",
        ),
    ),
    (
        "utilities",
        ("listrik", "air", "internet", "wifi", "pulsa", "token", "gas", "tagihan"),
    ),
    (
        "education",
        ("buku", "book", "kursus", "kuliah", "ukt", "spp", "semester", "kampus"),
    ),
    ("health", ("obat", "dokter", "vitamin", "gym", "klinik", "rumah sakit")),
    (
        "shopping",
        ("baju", "sepatu", "shopee", "tokopedia", "belanja", "beli"),
    ),
    (
        "entertainment",
        ("netflix", "spotify", "game", "nonton", "bioskop", "langganan"),
    ),
    ("housing", ("sewa", "kontrakan", "kos", "perbaikan", "renovasi")),
)


def parse_category(text: str) -> str | None:
    """Return a canonical spending category for the utterance, if recognisable.

    Returns ``None`` rather than guessing -- an uncategorised expense is stored
    with ``category=NULL`` instead of a fabricated label.
    """
    if not text:
        return None
    lowered = text.lower()
    for category, keywords in _CATEGORY_KEYWORDS:
        for keyword in keywords:
            if re.search(rf"\b{re.escape(keyword)}\b", lowered):
                return category
    return None


# --------------------------------------------------------------------------
# Dates
# --------------------------------------------------------------------------

_WEEKDAYS: dict[str, int] = {
    "senin": 0,
    "selasa": 1,
    "rabu": 2,
    "kamis": 3,
    "jumat": 4,
    "jum'at": 4,
    "sabtu": 5,
    "minggu": 6,
    "ahad": 6,
}

_ISO_DATE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")


def parse_date(text: str, *, today: date | None = None) -> date | None:
    """Extract a date from relative Indonesian/English phrases.

    Supported: ``2026-09-20``, "hari ini", "besok", "lusa", "kemarin",
    "minggu depan" / "next week", "tiga hari lagi", and weekday names
    ("senin" -> the next Monday, today if today is Monday).
    """
    if not text:
        return None
    today = today or date.today()
    lowered = text.lower()

    iso = _ISO_DATE.search(lowered)
    if iso:
        try:
            return date.fromisoformat(iso.group(1))
        except ValueError:
            return None

    if re.search(r"\bhari ini\b|\btoday\b", lowered):
        return today
    if re.search(r"\bbesok\b|\btomorrow\b", lowered):
        return today + timedelta(days=1)
    if re.search(r"\blusa\b", lowered):
        return today + timedelta(days=2)
    if re.search(r"\bkemarin\b|\byesterday\b", lowered):
        return today - timedelta(days=1)
    if re.search(r"\bminggu depan\b|\bnext week\b", lowered):
        return today + timedelta(days=7)
    if re.search(r"\bminggu ini\b|\bthis week\b", lowered):
        return today

    relative = re.search(r"\b(\d{1,3})\s*hari\s*(?:lagi|kemudian)\b", lowered)
    if relative:
        return today + timedelta(days=int(relative.group(1)))

    for name, weekday in _WEEKDAYS.items():
        if re.search(rf"\b{name}\b", lowered):
            delta = (weekday - today.weekday()) % 7
            return today + timedelta(days=delta)
    return None


def parse_estimate_minutes(text: str) -> int | None:
    """Extract a duration estimate ("2 jam", "90 menit", "1.5 hours")."""
    if not text:
        return None
    lowered = text.lower()
    hours = re.search(r"\b(\d+(?:[.,]\d+)?)\s*(?:jam|hours?|hrs?)\b", lowered)
    if hours:
        value = _to_decimal(hours.group(1), has_suffix=False)
        return int(value * 60)
    minutes = re.search(r"\b(\d+)\s*(?:menit|minutes?|mins?)\b", lowered)
    if minutes:
        return int(minutes.group(1))
    return None


# --------------------------------------------------------------------------
# Grades
# --------------------------------------------------------------------------

# A score must be signposted: either the score word introduces it, or an explicit
# fraction/verb does. The upper bound is deliberately loose (a course can score
# out of 150); ``EducationService.record_grade`` is what checks it against the
# component's ``max_score``.
_MAX_PLAUSIBLE_SCORE = Decimal("1000")

_SCORE_PATTERNS: tuple[re.Pattern[str], ...] = (
    # "nilai 90", "skor: 85", "score = 78"
    re.compile(
        r"\b(?:nilai|skor|score)\s*(?:=|:)?\s*(\d{1,3}(?:[.,]\d+)?)\b", re.IGNORECASE
    ),
    # "85/100"
    re.compile(r"\b(\d{1,3}(?:[.,]\d+)?)\s*/\s*100\b"),
    # "dapat 85", "got 85", "scored 85"
    re.compile(
        r"\b(?:dapat|dapet|meraih|got|scored?|earned)\s+(?:a\s+)?"
        r"(\d{1,3}(?:[.,]\d+)?)\b",
        re.IGNORECASE,
    ),
    # "= 90"
    re.compile(r"=\s*(\d{1,3}(?:[.,]\d+)?)\b"),
)

# A loose number, for the second pass only. The lookarounds reject digits that
# are part of a larger token, so "2026-01-05" does not offer up a score of 5.
_BARE_NUMBER = re.compile(r"(?<![\w.,/-])(\d{1,3}(?:[.,]\d+)?)(?![\w.,/-])")


def _acceptable_score(value: Decimal) -> bool:
    return Decimal(0) <= value <= _MAX_PLAUSIBLE_SCORE


def parse_grade_score(text: str, *, allow_bare: bool = False) -> Decimal | None:
    """Extract the score to record from "catat nilai UTS 85", or ``None``.

    A score must be signposted -- the score word introduces it, or an explicit
    fraction or verb does. A bare number is NOT taken as the score by default:
    "catat nilai tugas 1" names a component, it does not mean a score of 1, and
    asking "berapa nilainya?" costs the user one question while guessing costs
    them a wrong grade in the record that grade projection is computed from
    (spec 34).

    ``allow_bare`` relaxes that for a second pass. It is for text that has
    already had its resolved references -- the component title, the course code --
    removed, so the digits left over are the user's own score rather than part of
    a name. It takes the last such number: "catat nilai UTS 85" stripped of "UTS"
    leaves the 85.
    """
    if not text:
        return None
    for pattern in _SCORE_PATTERNS:
        match = pattern.search(text)
        if match is None:
            continue
        value = _to_decimal(match.group(1), has_suffix=False)
        if _acceptable_score(value):
            return value
    if not allow_bare:
        return None
    for raw in reversed(_BARE_NUMBER.findall(text)):
        value = _to_decimal(raw, has_suffix=False)
        if _acceptable_score(value):
            return value
    return None


# --------------------------------------------------------------------------
# Confirmation phrases
# --------------------------------------------------------------------------

_AFFIRMATIVES = frozenset(
    {
        "ya", "y", "yaa", "iya", "yoi", "yup", "ye", "yes", "yeah", "yep",
        "ok", "oke", "okay", "sip", "siap", "betul", "bener", "benar", "boleh",
        "lanjut", "lanjutkan", "setuju", "gas", "go", "approve", "approved",
        "confirm", "confirmed", "konfirmasi", "mantap", "silakan", "silahkan",
    }
)

_DENIALS = frozenset(
    {
        "tidak", "tdk", "no", "nggak", "ngga", "gak", "ga", "jangan", "batal",
        "batalkan", "cancel", "cancelled", "stop", "gausah", "gajadi", "ga jadi",
        "hold", "urungkan",
    }
)

_MAX_CONFIRMATION_TOKENS = 4


def _tokens(text: str) -> list[str]:
    return [token for token in re.split(r"[^a-z0-9]+", (text or "").lower()) if token]


def is_affirmation(text: str) -> bool:
    """True when the message reads as "yes, go ahead".

    Deliberately conservative: a leading affirmative in a SHORT message, with no
    denial word anywhere. A long sentence like "ya kemarin aku juga beli makan,
    catat aja" is not treated as approval for a pending action.
    """
    tokens = _tokens(text)
    if not tokens or len(tokens) > _MAX_CONFIRMATION_TOKENS:
        return False
    if any(token in _DENIALS for token in tokens):
        return False
    return tokens[0] in _AFFIRMATIVES


def is_denial(text: str) -> bool:
    """True when the message reads as "no, don't"."""
    tokens = _tokens(text)
    if not tokens or len(tokens) > _MAX_CONFIRMATION_TOKENS:
        return False
    return tokens[0] in _DENIALS
