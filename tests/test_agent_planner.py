"""Tests for deterministic intent classification, extraction and planning."""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal

from agent.planner.extraction import (
    parse_category,
    parse_date,
    parse_estimate_minutes,
    parse_money,
)
from agent.planner.intent import Intent, classify_intent, intent_from_value
from agent.planner.planner import PlannerFacts, build_plan


# ---- Money extraction ----
def test_parse_money_indonesian_forms() -> None:
    assert parse_money("Catat makan 35 ribu") == Decimal("35000.00")
    assert parse_money("bayar 35rb") == Decimal("35000.00")
    assert parse_money("beli 1.5jt") == Decimal("1500000.00")
    assert parse_money("spent Rp35.000") == Decimal("35000.00")
    assert parse_money("gaji 5 juta") == Decimal("5000000.00")
    assert parse_money("transfer 250000") == Decimal("250000.00")


def test_parse_money_rejects_ambiguous_small_numbers() -> None:
    # A bare "5" is not enough information to record a financial transaction.
    assert parse_money("catat makan 5") is None
    assert parse_money("gue punya 3 jam malam ini") is None
    assert parse_money("tidak ada angka") is None


# ---- Category / date / duration extraction ----
def test_parse_category() -> None:
    assert parse_category("Catat makan 35 ribu") == "food"
    assert parse_category("bayar gojek 20 ribu") == "transport"
    assert parse_category("beli token listrik 100 ribu") == "utilities"
    assert parse_category("sesuatu yang aneh") is None


def test_parse_date_relative_phrases() -> None:
    today = date(2026, 9, 14)  # a Monday
    assert parse_date("besok jam 8", today=today) == date(2026, 9, 15)
    assert parse_date("hari ini", today=today) == today
    assert parse_date("lusa", today=today) == date(2026, 9, 16)
    assert parse_date("minggu depan", today=today) == date(2026, 9, 21)
    assert parse_date("2026-10-01", today=today) == date(2026, 10, 1)
    assert parse_date("3 hari lagi", today=today) == date(2026, 9, 17)
    assert parse_date("rabu", today=today) == date(2026, 9, 16)


def test_parse_estimate_minutes() -> None:
    assert parse_estimate_minutes("gue punya 3 jam malam ini") == 180
    assert parse_estimate_minutes("butuh 90 menit") == 90
    assert parse_estimate_minutes("nothing here") is None


# ---- Intent classification ----
def test_classify_intent_indonesian_examples() -> None:
    assert classify_intent("Catat makan 35 ribu.").intent is Intent.LOG_EXPENSE
    assert classify_intent("Berapa spending gue bulan ini?").intent is Intent.SPENDING_SUMMARY
    # "minggu ini" makes this a deadline question rather than a bare listing.
    assert classify_intent("Apa task gue minggu ini?").intent is Intent.TASK_DEADLINES
    assert classify_intent("list task gue dong").intent is Intent.LIST_TASKS
    assert classify_intent("Deadline gue minggu ini apa?").intent is Intent.TASK_DEADLINES
    assert (
        classify_intent("Gue punya 3 jam malam ini, mending ngerjain apa?").intent
        is Intent.RECOMMEND
    )
    assert classify_intent("Berapa saldo gue?").intent is Intent.GET_BALANCE
    assert classify_intent("gaji 5 juta masuk").intent is Intent.LOG_INCOME
    assert classify_intent("transfer 100 ribu ke wallet").intent is Intent.TRANSFER


def test_classify_intent_academic_and_inventory() -> None:
    assert classify_intent("deadline ujian minggu ini").intent is Intent.ACADEMIC_DEADLINES
    assert classify_intent("nilai gue butuh berapa buat A?").intent is Intent.GRADE_PROJECTION
    assert classify_intent("stok ESP32 tinggal berapa?").intent is Intent.INVENTORY_STATUS
    assert classify_intent("project apa yang jalan?").intent is Intent.PROJECT_STATUS


def test_classify_intent_unknown_is_low_confidence() -> None:
    match = classify_intent("halo")
    assert match.intent is Intent.UNKNOWN
    assert match.confidence < 0.5
    assert classify_intent("").intent is Intent.UNKNOWN


def test_intent_from_value_is_lenient() -> None:
    assert intent_from_value(' "LOG_EXPENSE" ') is Intent.LOG_EXPENSE
    assert intent_from_value("log_expense.") is Intent.LOG_EXPENSE
    assert intent_from_value("nonsense") is Intent.UNKNOWN


# ---- Planning ----
def _facts(account_id: uuid.UUID | None = None, today: date | None = None) -> PlannerFacts:
    accounts = ((account_id, "Cash"),) if account_id else ()
    return PlannerFacts(accounts=accounts, today=today or date(2026, 9, 14))


def test_plan_expense_uses_extracted_entities() -> None:
    account_id = uuid.uuid4()
    match = classify_intent("Catat makan 35 ribu")
    plan = build_plan(match, "Catat makan 35 ribu", _facts(account_id))

    assert plan.clarification is None
    assert len(plan.calls) == 1
    call = plan.calls[0]
    assert call.tool == "finance.create_expense"
    assert call.arguments["amount"] == "35000.00"
    assert call.arguments["category"] == "food"
    assert call.arguments["account_id"] == str(account_id)


def test_plan_expense_without_amount_asks_for_clarification() -> None:
    plan = build_plan(
        classify_intent("catat makan"), "catat makan", _facts(uuid.uuid4())
    )
    assert plan.calls == ()
    assert plan.clarification is not None
    assert "jumlah" in plan.clarification.lower()


def test_plan_expense_without_account_asks() -> None:
    plan = build_plan(classify_intent("catat makan 35 ribu"), "catat makan 35 ribu", _facts())
    assert plan.calls == ()
    assert plan.clarification is not None


def test_plan_deadlines_covers_tasks_and_academics() -> None:
    """Spec example 3: a deadline question yields a structured list."""
    text = "Deadline gue minggu ini apa?"
    plan = build_plan(classify_intent(text), text, _facts())
    assert [call.tool for call in plan.calls] == [
        "tasks.get_upcoming_tasks",
        "tasks.get_overdue_tasks",
        "education.get_upcoming_academic_deadlines",
    ]


def test_plan_recommendation_gathers_inputs_and_notes_time_budget() -> None:
    """Spec example 4: recommend what to work on given available time."""
    text = "Gue punya 3 jam malam ini, mending ngerjain apa?"
    plan = build_plan(classify_intent(text), text, _facts())
    assert plan.notes["available_minutes"] == 180
    assert "tasks.list_tasks" in [call.tool for call in plan.calls]
    assert "education.get_upcoming_academic_deadlines" in [
        call.tool for call in plan.calls
    ]


def test_plan_create_task_extracts_due_date_and_estimate() -> None:
    text = "Besok jam 8 gue harus submit OS assignment, 2 jam"
    plan = build_plan(classify_intent(text), text, _facts(today=date(2026, 9, 14)))
    call = plan.calls[0]
    assert call.tool == "tasks.create_task"
    assert call.arguments["due_date"] == date(2026, 9, 15)
    assert call.arguments["estimated_minutes"] == 120


def test_plan_transfer_requires_destination_account() -> None:
    source = uuid.uuid4()
    facts = PlannerFacts(accounts=((source, "Cash"),), today=date(2026, 9, 14))
    plan = build_plan(classify_intent("transfer 100 ribu"), "transfer 100 ribu", facts)
    assert plan.calls == ()
    assert plan.clarification is not None
    assert "akun" in plan.clarification.lower()


def test_plan_transfer_with_named_destination() -> None:
    source, destination = uuid.uuid4(), uuid.uuid4()
    facts = PlannerFacts(
        accounts=((source, "Cash"), (destination, "Bank")), today=date(2026, 9, 14)
    )
    text = "transfer 100 ribu dari cash ke bank"
    plan = build_plan(classify_intent(text), text, facts)
    call = plan.calls[0]
    assert call.tool == "finance.create_transfer"
    assert call.arguments["from_account_id"] == str(source)
    assert call.arguments["to_account_id"] == str(destination)


def test_plan_grade_projection_resolves_course_and_target() -> None:
    course_id = uuid.uuid4()
    facts = PlannerFacts(
        courses=((course_id, "CS101", "Intro to CS"),), today=date(2026, 9, 14)
    )
    text = "CS101 butuh nilai berapa biar 90%?"
    plan = build_plan(classify_intent(text), text, facts)
    call = plan.calls[0]
    assert call.tool == "education.calculate_grade_projection"
    assert call.arguments["course_id"] == str(course_id)
    assert call.arguments["target_percent"] == "90"


def test_plan_unknown_intent_asks_for_clarification() -> None:
    plan = build_plan(classify_intent("halo dunia"), "halo dunia", _facts())
    assert plan.calls == ()
    assert plan.clarification is not None


def test_plan_complete_task_lists_tasks_and_asks_which() -> None:
    plan = build_plan(classify_intent("tandai selesai"), "tandai selesai", _facts())
    assert [call.tool for call in plan.calls] == ["tasks.list_tasks"]
    assert plan.clarification is not None


def test_plan_single_account_is_used_without_being_named() -> None:
    """Documented convenience: one account means the user need not name it."""
    account_id = uuid.uuid4()
    plan = build_plan(
        classify_intent("berapa saldo gue?"), "berapa saldo gue?", _facts(account_id)
    )
    assert plan.calls[0].arguments["account_id"] == str(account_id)


def test_plan_multiple_accounts_requires_a_name() -> None:
    facts = PlannerFacts(
        accounts=((uuid.uuid4(), "Cash"), (uuid.uuid4(), "Bank")),
        today=date(2026, 9, 14),
    )
    plan = build_plan(classify_intent("berapa saldo gue?"), "berapa saldo gue?", facts)
    assert plan.calls == ()
    assert plan.clarification is not None


def test_plan_expense_records_named_account_over_default() -> None:
    cash, bank = uuid.uuid4(), uuid.uuid4()
    facts = PlannerFacts(accounts=((cash, "Cash"), (bank, "Bank")), today=date.today())
    text = "catat makan 35 ribu pakai bank"
    plan = build_plan(classify_intent(text), text, facts)
    assert plan.calls[0].arguments["account_id"] == str(bank)


def test_plan_recent_date_phrase_is_preserved() -> None:
    today = date(2026, 9, 14)
    text = "catat makan 35 ribu kemarin"
    plan = build_plan(classify_intent(text), text, _facts(uuid.uuid4(), today))
    assert plan.calls[0].arguments["date"] == today - timedelta(days=1)
