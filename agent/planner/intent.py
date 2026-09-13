"""Deterministic intent classification (Phase 3).

Token cost is a first-class requirement (spec 9), so the common intents are
recognised with plain keyword rules in code rather than by asking a model. The
classifier also handles Indonesian, since that is how the user actually talks to
Chiro ("Catat makan 35 ribu").

An LLM is only consulted as a fallback for utterances no rule matches, and only
when a provider is configured (see ``apps.agent.nodes.understand``).

Being explicit and explainable matters: ``IntentMatch`` reports which keywords
fired, so behaviour can be debugged and tested without a model in the loop.

Spec reference: sections 8, 9, 34.
"""

from __future__ import annotations

import enum
import re
from dataclasses import dataclass, field


class Intent(enum.StrEnum):
    """What the user is asking for."""

    LOG_EXPENSE = "log_expense"
    LOG_INCOME = "log_income"
    TRANSFER = "transfer"
    GET_BALANCE = "get_balance"
    SPENDING_SUMMARY = "spending_summary"
    LIST_TRANSACTIONS = "list_transactions"
    CREATE_TASK = "create_task"
    LIST_TASKS = "list_tasks"
    COMPLETE_TASK = "complete_task"
    TASK_DEADLINES = "task_deadlines"
    PROJECT_STATUS = "project_status"
    ACADEMIC_DEADLINES = "academic_deadlines"
    RECORD_GRADE = "record_grade"
    GRADE_PROJECTION = "grade_projection"
    INVENTORY_STATUS = "inventory_status"
    ASSET_STATUS = "asset_status"
    RECOMMEND = "recommend"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class IntentMatch:
    """A classification result with its supporting evidence."""

    intent: Intent
    confidence: float
    matched: list[str] = field(default_factory=list)


# Ordered rules: the FIRST rule whose pattern matches wins, so put the more
# specific patterns first (e.g. "deadline ujian" before "deadline").
_RULES: tuple[tuple[Intent, str, float], ...] = (
    (
        Intent.RECOMMEND,
        r"\b(mending|sebaiknya|prioritas|prioritaskan|rekomendasi|saran|"
        r"should i|what should|prioriti[sz]e|recommend)\b",
        0.8,
    ),
    (
        Intent.ACADEMIC_DEADLINES,
        r"\b(ujian|ujian akhir|kelas|kuliah|mata kuliah|assignment|tugas kuliah|"
        r"academic|course|campus)\b.{0,30}\b(deadline|due|jatuh tempo)\b"
        r"|\b(deadline|due|jatuh tempo)\b.{0,30}\b(ujian|kuliah|mata kuliah|"
        r"assignment|course)\b",
        0.75,
    ),
    (
        # "catat nilai UTS 85". The recording verb must sit next to the score
        # word, and "nilai barang" is explicitly not a score -- that phrasing
        # belongs to ASSET_STATUS.
        Intent.RECORD_GRADE,
        r"\b(catat|catetin|nyatat|nyatet|input|masukin|simpan|record|update)\b"
        r".{0,30}?\b(nilai|skor|score)\b(?!\s+barang)",
        0.8,
    ),
    (
        Intent.GRADE_PROJECTION,
        r"\b(nilai|grade|ipk|gpa|projection|proyeksi|butuh berapa|"
        r"what grade|need on the final)\b",
        0.75,
    ),
    (
        Intent.TRANSFER,
        r"\b(transfer|pindah(?:kan)? (?:duit|uang)|top ?up|tarik tunai)\b",
        0.8,
    ),
    (
        Intent.LOG_INCOME,
        r"\b(gaji|salary|income|pemasukan|terima (?:duit|uang)|dapat (?:duit|uang)|"
        r"bonus|refund|uang masuk)\b",
        0.75,
    ),
    (
        Intent.LOG_EXPENSE,
        r"\b(catat|catetin|tambahin|bayar|beli|habis|keluar|spent|spend|"
        r"expense|pengeluaran|belanja)\b",
        0.7,
    ),
    (
        Intent.COMPLETE_TASK,
        r"\b(selesai|udah kelar|kelar|beres|done|finished|complete(?:d)?|"
        r"tandai selesai|mark done)\b",
        0.7,
    ),
    (
        Intent.SPENDING_SUMMARY,
        r"\b(spending|pengeluaran|boros|summary|rekap|total bulan ini|"
        r"berapa (?:abis|keluar))\b",
        0.75,
    ),
    (
        Intent.LIST_TRANSACTIONS,
        r"\b(transaksi terakhir|riwayat transaksi|list transaksi|riwayat|"
        r"recent transactions?|transaction history|last transactions?|"
        r"transaksi apa)\b",
        0.75,
    ),
    (
        Intent.GET_BALANCE,
        r"\b(saldo|balance|duit gue|uang gue|sisa (?:duit|uang)|"
        r"how much (?:money|do i have))\b",
        0.75,
    ),
    (
        Intent.CREATE_TASK,
        r"\b(buat(?:in)? (?:task|tugas|todo|to-do)|tambah(?:in)? (?:task|tugas)|"
        r"inget(?:in)?|remind me|reminder|add (?:a )?task|i (?:have to|need to) submit|"
        r"harus submit|harus (?:kerjain|selesaiin))\b",
        0.75,
    ),
    (
        Intent.TASK_DEADLINES,
        r"\b(deadline|due date|jatuh tempo|overdue|telat|terlambat|"
        r"minggu ini|this week)\b",
        0.6,
    ),
    (
        Intent.LIST_TASKS,
        r"\b(task|tasks|tugas|todo|to-do|to do list|pekerjaan)\b",
        0.65,
    ),
    (
        Intent.PROJECT_STATUS,
        r"\b(project|projects|proyek|milestone|progress)\b",
        0.7,
    ),
    (
        Intent.INVENTORY_STATUS,
        r"\b(stok|stock|inventory|persediaan|barang habis|low stock)\b",
        0.75,
    ),
    (
        Intent.ASSET_STATUS,
        r"\b(asset|assets|aset|barang gue|inventory value|nilai barang)\b",
        0.7,
    ),
)

_COMPILED: tuple[tuple[Intent, re.Pattern[str], float], ...] = tuple(
    (intent, re.compile(pattern, re.IGNORECASE), confidence)
    for intent, pattern, confidence in _RULES
)


def classify_intent(text: str) -> IntentMatch:
    """Classify ``text`` using deterministic keyword rules.

    Returns ``Intent.UNKNOWN`` with low confidence when nothing matches, which
    the agent treats as "ask for clarification (or consult the LLM once)".
    """
    normalized = (text or "").strip()
    if not normalized:
        return IntentMatch(intent=Intent.UNKNOWN, confidence=0.0, matched=[])

    for intent, pattern, confidence in _COMPILED:
        match = pattern.search(normalized)
        if match:
            return IntentMatch(
                intent=intent,
                confidence=confidence,
                matched=[match.group(0).lower()],
            )

    return IntentMatch(intent=Intent.UNKNOWN, confidence=0.1, matched=[])


def all_intent_values() -> list[str]:
    """Every intent value except ``UNKNOWN`` (used for LLM fallback prompts)."""
    return [intent.value for intent in Intent if intent is not Intent.UNKNOWN]


def intent_from_value(value: str) -> Intent:
    """Parse an intent value coming from an LLM response (lenient, sanitized)."""
    cleaned = (value or "").strip().lower().strip("\"'`.,")
    for intent in Intent:
        if intent.value == cleaned:
            return intent
    return Intent.UNKNOWN
