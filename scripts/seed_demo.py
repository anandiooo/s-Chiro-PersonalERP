#!/usr/bin/env python
"""Seed a demo dataset so the API and agent have something to talk about.

    conda run -n chiro python scripts/seed_demo.py

Creates one cash account, a month of expenses/income, a couple of projects with
milestones, tasks (including an overdue one), a course with graded components and
some inventory. Safe to re-run: it checks for existing rows first.

This is a development helper. It writes through the domain services, so every row
is validated and audited exactly like a real user action (spec 37).
"""

from __future__ import annotations

import asyncio
from datetime import date, timedelta
from decimal import Decimal

from domains.education.schemas import AssignmentCreate, CourseCreate
from domains.education.service import EducationService
from domains.finance.models import Account
from domains.finance.schemas import ExpenseCreate, IncomeCreate
from domains.finance.service import FinanceService
from domains.inventory.schemas import InventoryItemCreate
from domains.inventory.service import InventoryService
from domains.projects.schemas import MilestoneCreate, ProjectCreate
from domains.projects.service import ProjectService
from domains.tasks.schemas import TaskCreate
from domains.tasks.service import TaskService
from infrastructure.database.session import dispose_engine, get_session_factory
from sqlalchemy import func, select


async def main() -> None:
    today = date.today()
    factory = get_session_factory()

    async with factory() as session:
        count = await session.execute(select(func.count()).select_from(Account))
        if count.scalar_one() > 0:
            print("Database already contains accounts; nothing to do.")
            return

        finance = FinanceService(session, source="seed")
        account = await finance.create_account(name="Cash", type="cash", currency="IDR")
        await finance.create_income(
            IncomeCreate(
                account_id=account.id,
                amount=Decimal("8000000"),
                category="salary",
                description="Monthly salary",
                date=today.replace(day=1),
            )
        )
        for days_ago, amount, category, note in (
            (1, "35000", "food", "Makan siang"),
            (2, "120000", "food", "Groceries"),
            (3, "25000", "transport", "Gojek"),
            (5, "150000", "utilities", "Token listrik"),
            (7, "45000", "food", "Kopi"),
        ):
            await finance.create_expense(
                ExpenseCreate(
                    account_id=account.id,
                    amount=Decimal(amount),
                    category=category,
                    description=note,
                    date=today - timedelta(days=days_ago),
                )
            )

        projects = ProjectService(session, source="seed")
        project = await projects.create_project(
            ProjectCreate(
                name="CHIRO",
                description="Personal ERP + agent",
                priority="high",
                due_date=today + timedelta(days=60),
            )
        )
        await projects.create_milestone(project.id, MilestoneCreate(name="Agent core"))
        await projects.create_milestone(project.id, MilestoneCreate(name="Telegram"))

        tasks = TaskService(session, source="seed")
        await tasks.create_task(
            TaskCreate(
                title="Submit OS assignment",
                due_date=today + timedelta(days=2),
                priority="high",
                estimated_minutes=120,
                project_id=project.id,
                tags=["university"],
            )
        )
        await tasks.create_task(
            TaskCreate(
                title="Pay electricity bill",
                due_date=today - timedelta(days=1),
                priority="critical",
            )
        )

        education = EducationService(session, source="seed")
        course = await education.create_course(
            CourseCreate(code="CS101", name="Intro to Computer Science", term="2026-1", credits=3)
        )
        await education.create_assignment(
            AssignmentCreate(
                course_id=course.id,
                title="Lab 1",
                due_date=today + timedelta(days=5),
                weight_percent=Decimal("30"),
            )
        )

        inventory = InventoryService(session, source="seed")
        await inventory.add_item(
            InventoryItemCreate(
                name="ESP32", category="electronics", quantity=3, min_quantity=5, unit="pcs"
            )
        )

        await session.commit()

    await dispose_engine()
    print("Demo data seeded.")


if __name__ == "__main__":
    asyncio.run(main())
