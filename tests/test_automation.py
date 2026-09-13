"""Tests for the scheduler and the automation jobs (Phase 6)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import cast

import pytest
from domains.finance.schemas import ExpenseCreate
from domains.finance.service import FinanceService
from domains.tasks.schemas import TaskCreate
from domains.tasks.service import TaskService
from infrastructure.automation.jobs import JobRunner, SessionFactory
from infrastructure.automation.notifier import RecordingNotifier
from infrastructure.automation.scheduler import Scheduler
from sqlalchemy.ext.asyncio import AsyncSession


class _SessionContext:
    """Minimal async context manager yielding an existing session."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def __aenter__(self) -> AsyncSession:
        return self._session

    async def __aexit__(self, *exc_info: object) -> bool:
        return False


def _runner(
    session: AsyncSession, notifier: RecordingNotifier, today: date | None = None
) -> JobRunner:
    factory = cast(SessionFactory, lambda: _SessionContext(session))
    return JobRunner(factory, notifier, today=(lambda: today) if today else date.today)


# ---- Scheduler mechanics ----
async def test_scheduler_runs_only_due_jobs() -> None:
    calls: list[str] = []

    async def job_a() -> None:
        calls.append("a")

    async def job_b() -> None:
        calls.append("b")

    scheduler = Scheduler()
    scheduler.register("a", job_a, interval=timedelta(hours=1))
    scheduler.register("b", job_b, interval=timedelta(hours=1))

    now = datetime.now(UTC)
    ran = await scheduler.run_due(now=now)
    assert sorted(ran) == ["a", "b"]
    assert calls == ["a", "b"]

    # Nothing is due immediately afterwards.
    assert await scheduler.run_due(now=now) == []
    # ...but everything is due once the interval has elapsed.
    later = now + timedelta(hours=1, seconds=1)
    assert sorted(await scheduler.run_due(now=later)) == ["a", "b"]


async def test_scheduler_isolates_job_failures() -> None:
    async def broken() -> None:
        raise RuntimeError("boom")

    scheduler = Scheduler()
    scheduler.register("broken", broken, interval=timedelta(minutes=5))

    # run_due must not raise, and the error must be recorded on the job.
    ran = await scheduler.run_due()
    assert ran == ["broken"]

    # A failing job does not stop other jobs from running.
    async def healthy() -> None:
        return None

    scheduler.register("healthy", healthy, interval=timedelta(minutes=5))
    assert sorted(await scheduler.run_due(now=datetime.now(UTC) + timedelta(hours=1))) == [
        "broken",
        "healthy",
    ]


def test_scheduler_rejects_a_non_positive_interval() -> None:
    scheduler = Scheduler()
    with pytest.raises(ValueError):
        scheduler.register("bad", _noop, interval=timedelta(0))


async def _noop() -> None:
    return None


async def test_scheduler_start_and_stop() -> None:
    scheduler = Scheduler(tick_seconds=0.01)
    scheduler.register("noop", _noop, interval=timedelta(hours=1))

    scheduler.start()
    assert scheduler.running is True
    scheduler.start()  # idempotent
    await scheduler.stop()
    assert scheduler.running is False


# ---- Jobs ----
async def test_daily_priorities_reports_overdue_and_today(
    db_session: AsyncSession,
) -> None:
    today = date(2026, 9, 14)
    service = TaskService(db_session)
    await service.create_task(TaskCreate(title="Late report", due_date=today - timedelta(days=2)))
    await service.create_task(TaskCreate(title="Today essay", due_date=today))
    await service.create_task(TaskCreate(title="Later", due_date=today + timedelta(days=30)))

    notifier = RecordingNotifier()
    message = await _runner(db_session, notifier, today).daily_priorities()

    assert "Late report" in message
    assert "Today essay" in message
    assert "Later" not in message
    assert notifier.messages == [message]


async def test_daily_priorities_is_quiet_when_there_is_nothing(
    db_session: AsyncSession,
) -> None:
    notifier = RecordingNotifier()
    message = await _runner(db_session, notifier, date(2026, 9, 14)).daily_priorities()
    assert "Tidak ada task" in message


async def test_deadline_reminders_silent_without_deadlines(
    db_session: AsyncSession,
) -> None:
    notifier = RecordingNotifier()
    runner = _runner(db_session, notifier, date(2026, 9, 14))

    assert await runner.deadline_reminders(days=3) == ""
    assert notifier.messages == []


async def test_deadline_reminders_covers_tasks_and_academics(
    db_session: AsyncSession,
) -> None:
    today = date(2026, 9, 14)
    await TaskService(db_session).create_task(
        TaskCreate(title="Submit essay", due_date=today + timedelta(days=2))
    )

    from domains.education.schemas import AssignmentCreate, CourseCreate
    from domains.education.service import EducationService

    education = EducationService(db_session)
    course = await education.create_course(CourseCreate(code="CS101", name="Intro", credits=3))
    await education.create_assignment(
        AssignmentCreate(
            course_id=course.id,
            title="Lab 1",
            due_date=today + timedelta(days=1),
            weight_percent=Decimal("20"),
        )
    )

    notifier = RecordingNotifier()
    message = await _runner(db_session, notifier, today).deadline_reminders(days=3)

    assert "Submit essay" in message
    assert "Lab 1" in message
    assert notifier.messages == [message]


async def test_spending_anomalies_detects_and_notifies(db_session: AsyncSession) -> None:
    today = date(2026, 9, 14)
    account = await FinanceService(db_session).create_account(name="Cash")
    service = FinanceService(db_session)

    # Previous months: modest food spending.
    for month in (6, 7, 8):
        await service.create_expense(
            ExpenseCreate(
                account_id=account.id,
                amount=Decimal("100000"),
                category="food",
                date=date(2026, month, 10),
            )
        )
    # This month: far above the baseline.
    await service.create_expense(
        ExpenseCreate(
            account_id=account.id,
            amount=Decimal("900000"),
            category="food",
            date=date(2026, 9, 5),
        )
    )

    notifier = RecordingNotifier()
    message = await _runner(db_session, notifier, today).spending_anomalies()

    assert "food" in message
    assert "Rp900.000" in message
    assert notifier.messages == [message]


async def test_spending_anomalies_is_silent_when_normal(
    db_session: AsyncSession,
) -> None:
    today = date(2026, 9, 14)
    account = await FinanceService(db_session).create_account(name="Cash")
    service = FinanceService(db_session)
    for month in (7, 8, 9):
        await service.create_expense(
            ExpenseCreate(
                account_id=account.id,
                amount=Decimal("100000"),
                category="food",
                date=date(2026, month, 10),
            )
        )

    notifier = RecordingNotifier()
    assert await _runner(db_session, notifier, today).spending_anomalies() == ""
    assert notifier.messages == []


async def test_weekly_review_summarizes_the_state(db_session: AsyncSession) -> None:
    today = date(2026, 9, 14)
    account = await FinanceService(db_session).create_account(name="Cash")
    await FinanceService(db_session).create_expense(
        ExpenseCreate(
            account_id=account.id,
            amount=Decimal("150000"),
            category="food",
            date=today,
        )
    )
    await TaskService(db_session).create_task(
        TaskCreate(title="Late thing", due_date=today - timedelta(days=1))
    )

    from domains.inventory.schemas import InventoryItemCreate
    from domains.inventory.service import InventoryService

    await InventoryService(db_session).add_item(
        InventoryItemCreate(name="ESP32", quantity=1, min_quantity=5)
    )

    notifier = RecordingNotifier()
    message = await _runner(db_session, notifier, today).weekly_review()

    assert "Weekly review" in message
    assert "Rp150.000" in message
    assert "ESP32" in message
    assert notifier.messages == [message]
