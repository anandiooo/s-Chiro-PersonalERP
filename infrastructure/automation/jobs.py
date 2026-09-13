"""Automation jobs (Phase 6).

Each job follows the same split spec section 24 requires: deterministic code in
the domain services detects the event and computes the numbers, and only then (if
a provider is configured) does the LLM phrase it. The LLM never scans raw data.

Jobs take their dependencies (session factory, notifier) explicitly, so they can
be exercised in a test without the scheduler or a chat channel.

Spec reference: sections 23, 24, 27.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from decimal import Decimal

from apps.agent.prompts.formatting import format_idr
from core.logging import get_logger
from domains.education.service import EducationService
from domains.finance.service import FinanceService
from domains.inventory.service import InventoryService
from domains.tasks.service import TaskService
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from infrastructure.automation.notifier import Notifier

logger = get_logger("chiro.jobs")

# A real type alias (PEP 695) rather than a bare assignment, so type checkers and
# IDEs treat it as a type everywhere it is used.
type SessionFactory = async_sessionmaker[AsyncSession]


class JobRunner:
    """Builds the scheduled jobs, closed over their dependencies."""

    def __init__(
        self,
        session_factory: SessionFactory,
        notifier: Notifier,
        *,
        today: Callable[[], date] = date.today,
    ) -> None:
        self._session_factory = session_factory
        self._notifier = notifier
        self._today = today

    # ---- Morning priorities (spec 23: "give me today's priorities") ----
    async def daily_priorities(self) -> str:
        today = self._today()
        async with self._session_factory() as session:
            tasks = TaskService(session, source="scheduler")
            overdue = await tasks.get_overdue_tasks(today=today, limit=10)
            due_today = [
                task
                for task in await tasks.list_tasks(open_only=True, limit=50)
                if task.due_date == today
            ]
            await session.commit()

        lines = [f"Prioritas hari ini ({today.isoformat()}):"]
        if overdue:
            lines.append(f"• {len(overdue)} task telat:")
            lines.extend(
                f"  - {task.title} (due {task.due_date})" for task in overdue[:5]
            )
        if due_today:
            lines.append(f"• {len(due_today)} task jatuh tempo hari ini:")
            lines.extend(f"  - {task.title}" for task in due_today[:5])
        if not overdue and not due_today:
            lines.append("• Tidak ada task telat atau jatuh tempo hari ini.")

        message = "\n".join(lines)
        return await self._deliver("daily_priorities", message)

    # ---- Deadline reminders (spec 23) ----
    async def deadline_reminders(self, *, days: int = 3) -> str:
        today = self._today()
        async with self._session_factory() as session:
            tasks = TaskService(session, source="scheduler")
            upcoming = await tasks.get_upcoming_tasks(days=days, today=today, limit=10)
            education = EducationService(session, source="scheduler")
            academic = await education.get_upcoming_academic_deadlines(days=days, today=today)
            await session.commit()

        lines: list[str] = []
        if upcoming:
            lines.append(f"Task jatuh tempo dalam {days} hari:")
            lines.extend(
                f"• {task.title} (due {task.due_date})" for task in upcoming[:5]
            )
        if academic:
            lines.append(f"Deadline akademik dalam {days} hari:")
            lines.extend(
                f"• {item.due_date} {item.course_code} — {item.title}"
                for item in academic[:5]
            )
        if not lines:
            return ""

        message = "\n".join(lines)
        return await self._deliver("deadline_reminders", message)

    # ---- Weekly review (spec 23) ----
    async def weekly_review(self) -> str:
        today = self._today()
        async with self._session_factory() as session:
            tasks = TaskService(session, source="scheduler")
            summary = await tasks.get_summary(today=today)
            finance = FinanceService(session, source="scheduler")
            monthly = await finance.get_monthly_summary(year=today.year, month=today.month)
            inventory = InventoryService(session, source="scheduler")
            low_stock = await inventory.low_stock_items(limit=5)
            open_projects = await _open_project_count(session)
            await session.commit()

        lines = [
            f"Weekly review ({today.isoformat()}):",
            f"• Task terbuka: {summary.total_open} "
            f"(telat {summary.overdue}, hari ini {summary.due_today})",
            f"• Pengeluaran bulan ini: {format_idr(monthly.total_expense)} "
            f"(pemasukan {format_idr(monthly.total_income)})",
        ]
        if open_projects:
            lines.append(f"• Project aktif: {open_projects}")
        if low_stock:
            lines.append(
                "• Stok menipis: "
                + ", ".join(f"{item.name} ({item.quantity})" for item in low_stock)
            )

        message = "\n".join(lines)
        return await self._deliver("weekly_review", message)

    # ---- Spending anomalies (spec 24: unusual spending) ----
    async def spending_anomalies(self) -> str:
        today = self._today()
        async with self._session_factory() as session:
            finance = FinanceService(session, source="scheduler")
            anomalies = await finance.detect_spending_anomalies(
                threshold=Decimal("1.5"), min_amount=Decimal("50000"), today=today
            )
            await session.commit()

        if not anomalies:
            return ""

        lines = ["Pengeluaran tidak biasa bulan ini:"]
        lines.extend(
            f"• {item.category}: {format_idr(item.current_total)} "
            f"(biasanya {format_idr(item.baseline_average)})"
            for item in anomalies
        )
        message = "\n".join(lines)
        return await self._deliver("spending_anomalies", message)

    # ---- Internals ----
    async def _deliver(self, job: str, message: str) -> str:
        """Send a job's message and leave a trace of what was delivered."""
        logger.info("job.delivered", extra={"job": job, "chars": len(message)})
        await self._notifier.notify(message)
        return message


async def _open_project_count(session: AsyncSession) -> int:
    """Number of open projects (a count, not raw rows -- spec 9)."""
    from domains.projects.models import ProjectStatus
    from domains.projects.service import ProjectService

    projects = ProjectService(session, source="scheduler")
    count = 0
    for status in (ProjectStatus.PLANNING, ProjectStatus.ACTIVE):
        count += len(await projects.list_projects(status=status, limit=50))
    return count
