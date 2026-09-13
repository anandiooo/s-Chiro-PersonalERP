"""Deterministic planning: intent + entities -> concrete tool calls (Phase 3).

The planner is pure: it is handed the intent, the raw utterance and a small
``PlannerFacts`` snapshot (accounts, courses, today) and returns a ``Plan`` of
tool calls with fully-formed arguments. No LLM, no database access -- which makes
the most safety-relevant part of the agent trivially testable (spec RULE 5).

If a required piece of information cannot be resolved (an amount, a target
account, a course), the planner does NOT guess. It returns the calls it can
justify plus a ``clarification`` question, which is exactly the behaviour spec
section 34 asks for.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from agent.planner.extraction import (
    parse_category,
    parse_date,
    parse_estimate_minutes,
    parse_grade_score,
    parse_money,
)
from agent.planner.intent import Intent, IntentMatch

DEFAULT_TARGET_PERCENT = Decimal("85")

# (component id, kind, course id, course code, component title)
ComponentRef = tuple[uuid.UUID, str, uuid.UUID, str, str]


@dataclass(frozen=True)
class PlannedCall:
    """One tool invocation the agent intends to make."""

    tool: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Plan:
    """An ordered set of tool calls, plus anything the user must clarify."""

    intent: Intent
    calls: tuple[PlannedCall, ...] = ()
    clarification: str | None = None
    # Deterministic notes for the response builder (e.g. an available time budget).
    notes: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PlannerFacts:
    """Pre-fetched, read-only context the planner may use to resolve references."""

    accounts: tuple[tuple[uuid.UUID, str], ...] = ()
    courses: tuple[tuple[uuid.UUID, str, str], ...] = ()  # (id, code, name)
    components: tuple[ComponentRef, ...] = ()
    today: date = field(default_factory=date.today)


def _match_by_name[IdentifierT](
    text: str, candidates: tuple[tuple[IdentifierT, str], ...]
) -> IdentifierT | None:
    """Find the candidate whose name appears in the utterance (longest wins)."""
    lowered = text.lower()
    best: tuple[int, IdentifierT] | None = None
    for identifier, name in candidates:
        if not name:
            continue
        if re.search(rf"\b{re.escape(name.lower())}\b", lowered):
            length = len(name)
            if best is None or length > best[0]:
                best = (length, identifier)
    return best[1] if best else None


def _resolve_account(text: str, facts: PlannerFacts) -> uuid.UUID | None:
    """Resolve the account to use.

    A named account wins. Otherwise, when exactly one account exists, that one is
    used -- a documented convenience so "Catat makan 35 ribu" works without the
    user naming an account every time. With several accounts and no name, the
    agent asks.
    """
    named = _match_by_name(text, facts.accounts)
    if named is not None:
        return named
    if len(facts.accounts) == 1:
        return facts.accounts[0][0]
    return None


def _resolve_course(text: str, facts: PlannerFacts) -> uuid.UUID | None:
    """Resolve a course by code or name mentioned in the utterance."""
    by_name = _match_by_name(text, tuple((cid, name) for cid, _code, name in facts.courses))
    if by_name is not None:
        return by_name
    return _match_by_name(text, tuple((cid, code) for cid, code, _name in facts.courses))


def _resolve_component(text: str, facts: PlannerFacts) -> ComponentRef | None:
    """Resolve which graded component an utterance refers to, by title.

    Matching is by the component's own title ("Tugas 1", "UTS"), and a course
    named in the same sentence narrows the search first -- "nilai UTS Aljabar"
    should not resolve to another course's UTS. When nothing matches, ``None``
    comes back and the caller asks, rather than recording a score against an
    arbitrary component (spec 34).
    """
    candidates = facts.components
    course_id = _resolve_course(text, facts)
    if course_id is not None:
        scoped = tuple(c for c in candidates if c[2] == course_id)
        if scoped:
            candidates = scoped
    matched = _match_by_name(text, tuple((c, c[4]) for c in candidates))
    return matched


def _target_percent(text: str) -> Decimal:
    """Extract a target grade percentage, defaulting to a documented 85."""
    explicit = re.search(r"\b(\d{1,3}(?:[.,]\d+)?)\s*%", text)
    if explicit:
        value = Decimal(explicit.group(1).replace(",", "."))
        if 0 <= value <= 100:
            return value
    after_nilai = re.search(r"\bnilai\s+(\d{1,3}(?:[.,]\d+)?)\b", text, re.IGNORECASE)
    if after_nilai:
        value = Decimal(after_nilai.group(1).replace(",", "."))
        if 0 <= value <= 100:
            return value
    return DEFAULT_TARGET_PERCENT


def build_plan(match: IntentMatch, text: str, facts: PlannerFacts) -> Plan:
    """Translate an intent and its entities into tool calls."""
    intent = match.intent

    # ---- Finance ----
    if intent in {Intent.LOG_EXPENSE, Intent.LOG_INCOME}:
        amount = parse_money(text)
        if amount is None:
            return Plan(
                intent=intent,
                clarification=(
                    "Berapa jumlahnya? Sebutkan angkanya, misalnya "
                    "'catat makan 35 ribu'."
                ),
            )
        account_id = _resolve_account(text, facts)
        if account_id is None:
            return Plan(
                intent=intent,
                clarification=(
                    "Akun mana yang mau dipakai? Sebutkan nama akunnya."
                    if facts.accounts
                    else "Belum ada akun keuangan. Buat akun dulu."
                ),
            )
        tool = (
            "finance.create_expense"
            if intent is Intent.LOG_EXPENSE
            else "finance.create_income"
        )
        return Plan(
            intent=intent,
            calls=(
                PlannedCall(
                    tool=tool,
                    arguments={
                        "account_id": str(account_id),
                        "amount": str(amount),
                        "category": parse_category(text),
                        "description": text.strip(),
                        "date": parse_date(text, today=facts.today),
                    },
                ),
            ),
        )

    if intent is Intent.TRANSFER:
        amount = parse_money(text)
        source_id = _resolve_account(text, facts)
        if amount is None or source_id is None:
            return Plan(
                intent=intent,
                clarification="Transfer berapa, dan dari akun mana ke akun mana?",
            )
        destination = _match_by_name(
            text, tuple((cid, name) for cid, name in facts.accounts if cid != source_id)
        )
        if destination is None:
            return Plan(
                intent=intent,
                clarification="Ke akun mana transfernya?",
            )
        return Plan(
            intent=intent,
            calls=(
                PlannedCall(
                    tool="finance.create_transfer",
                    arguments={
                        "from_account_id": str(source_id),
                        "to_account_id": str(destination),
                        "amount": str(amount),
                        "description": text.strip(),
                        "date": parse_date(text, today=facts.today),
                    },
                ),
            ),
        )

    if intent is Intent.GET_BALANCE:
        account_id = _resolve_account(text, facts)
        if account_id is None:
            return Plan(
                intent=intent,
                clarification=(
                    "Akun mana?" if facts.accounts else "Belum ada akun keuangan."
                ),
            )
        return Plan(
            intent=intent,
            calls=(
                PlannedCall("finance.get_balance", {"account_id": str(account_id)}),
            ),
        )

    if intent is Intent.SPENDING_SUMMARY:
        return Plan(
            intent=intent,
            calls=(
                PlannedCall(
                    "finance.get_monthly_summary",
                    {
                        "year": facts.today.year,
                        "month": facts.today.month,
                    },
                ),
            ),
            notes={"year": facts.today.year, "month": facts.today.month},
        )

    if intent is Intent.LIST_TRANSACTIONS:
        return Plan(
            intent=intent,
            calls=(PlannedCall("finance.list_transactions", {"limit": 10}),),
        )

    # ---- Tasks ----
    if intent is Intent.CREATE_TASK:
        due = parse_date(text, today=facts.today)
        estimate = parse_estimate_minutes(text)
        return Plan(
            intent=intent,
            calls=(
                PlannedCall(
                    "tasks.create_task",
                    arguments={
                        "title": _task_title(text),
                        "due_date": due,
                        "estimated_minutes": estimate,
                    },
                ),
            ),
        )

    if intent is Intent.LIST_TASKS:
        return Plan(
            intent=intent,
            calls=(
                PlannedCall("tasks.list_tasks", {"open_only": True, "limit": 20}),
            ),
        )

    if intent is Intent.COMPLETE_TASK:
        return Plan(
            intent=intent,
            calls=(PlannedCall("tasks.list_tasks", {"open_only": True, "limit": 20}),),
            clarification="Task yang mana? Sebutkan judulnya.",
        )

    if intent is Intent.TASK_DEADLINES:
        return Plan(
            intent=intent,
            calls=(
                PlannedCall("tasks.get_upcoming_tasks", {"days": 7}),
                PlannedCall("tasks.get_overdue_tasks", {}),
                PlannedCall("education.get_upcoming_academic_deadlines", {"days": 7}),
            ),
            notes={"days": 7},
        )

    # ---- Education ----
    if intent is Intent.ACADEMIC_DEADLINES:
        return Plan(
            intent=intent,
            calls=(
                PlannedCall("education.get_upcoming_academic_deadlines", {"days": 7}),
            ),
            notes={"days": 7},
        )

    if intent is Intent.RECORD_GRADE:
        component = _resolve_component(text, facts)
        # Titles carry digits ("Tugas 1"), so the references we did resolve are
        # lifted out before looking for a bare score. "Catat nilai tugas 1" then
        # has no number left to confuse with a score, while "catat nilai UTS 85"
        # still has its 85.
        residue = (
            _strip_names(text, (component[4], component[3]))
            if component is not None
            else text
        )
        score = parse_grade_score(residue, allow_bare=True)
        if score is None or component is None:
            questions = []
            if score is None:
                questions.append(
                    "Berapa nilainya? Sebutkan angkanya, misalnya "
                    "'catat nilai UTS 85'."
                )
            if component is None:
                questions.append(_component_question(facts))
            return Plan(intent=intent, clarification=" ".join(questions))
        return Plan(
            intent=intent,
            calls=(
                PlannedCall(
                    "education.record_grade",
                    {
                        "kind": component[1],
                        "component_id": str(component[0]),
                        "score": str(score),
                    },
                ),
            ),
            notes={
                "course_code": component[3],
                "component_title": component[4],
                "score": str(score),
            },
        )

    if intent is Intent.GRADE_PROJECTION:
        course_id = _resolve_course(text, facts)
        target = _target_percent(text)
        if course_id is None:
            return Plan(
                intent=intent,
                calls=(PlannedCall("education.list_courses", {}),),
                clarification="Mata kuliah yang mana?",
            )
        return Plan(
            intent=intent,
            calls=(
                PlannedCall(
                    "education.calculate_grade_projection",
                    {"course_id": str(course_id), "target_percent": str(target)},
                ),
                PlannedCall("education.get_course", {"course_id": str(course_id)}),
            ),
            notes={"target_percent": str(target)},
        )

    # ---- Projects ----
    if intent is Intent.PROJECT_STATUS:
        return Plan(
            intent=intent,
            calls=(PlannedCall("projects.list_projects", {"limit": 10}),),
        )

    # ---- Inventory / assets ----
    if intent is Intent.INVENTORY_STATUS:
        return Plan(
            intent=intent,
            calls=(
                PlannedCall("inventory.low_stock_items", {}),
                PlannedCall("inventory.list_inventory", {"limit": 20}),
            ),
        )

    if intent is Intent.ASSET_STATUS:
        return Plan(
            intent=intent,
            calls=(PlannedCall("assets.list_assets", {"limit": 20}),),
        )

    # ---- Recommendation (spec example 4) ----
    if intent is Intent.RECOMMEND:
        available = parse_estimate_minutes(text)
        return Plan(
            intent=intent,
            calls=(
                PlannedCall("tasks.list_tasks", {"open_only": True, "limit": 20}),
                PlannedCall("tasks.get_overdue_tasks", {}),
                PlannedCall("tasks.get_upcoming_tasks", {"days": 14}),
                PlannedCall("education.get_upcoming_academic_deadlines", {"days": 14}),
            ),
            notes={"available_minutes": available} if available else {},
        )

    return Plan(
        intent=Intent.UNKNOWN,
        clarification=(
            "Aku belum paham maksudnya. Coba sebutkan lebih spesifik, misalnya "
            "'catat makan 35 ribu' atau 'task apa minggu ini?'."
        ),
    )


def _strip_names(text: str, names: tuple[str, ...]) -> str:
    """Blank out resolved reference names so their digits stop being ambiguous."""
    stripped = text
    for name in names:
        if name:
            stripped = re.sub(
                rf"\b{re.escape(name)}\b", " ", stripped, flags=re.IGNORECASE
            )
    return stripped


def _component_question(facts: PlannerFacts) -> str:
    """Ask which graded component the user meant, listing what actually exists.

    Naming the candidates is what makes the question answerable: "komponen yang
    mana?" on its own leaves the user guessing at titles they cannot see.
    """
    if not facts.components:
        return (
            "Belum ada assignment atau ujian yang tercatat, jadi belum ada "
            "komponen yang bisa dinilai."
        )
    titles = sorted({component[4] for component in facts.components})
    shown = ", ".join(titles[:10])
    more = "" if len(titles) <= 10 else f" (+{len(titles) - 10} lainnya)"
    return f"Komponen yang mana? Yang tercatat: {shown}{more}."


def _task_title(text: str) -> str:
    """Derive a task title from the utterance.

    Strips the leading command words ("buat task", "ingetin aku") and keeps the
    remainder, which is what the user actually described. Truncated to the
    schema's limit.
    """
    cleaned = re.sub(
        r"^\s*(tolong\s+)?(buat(?:in)?|tambah(?:in)?|add|create|inget(?:in)?|"
        r"remind me(?: to)?|reminder)[,:]?\s*(task|tugas|todo|to-do)?[:,]?\s*",
        "",
        text.strip(),
        flags=re.IGNORECASE,
    )
    cleaned = cleaned or text.strip()
    return cleaned[:200]
