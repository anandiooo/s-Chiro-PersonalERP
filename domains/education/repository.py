"""Education repository (Phase 2).

Deadlines and grade components are queried in SQL so the agent receives only the
rows it needs (spec section 9).

Spec reference: sections 6, 9, 18.
"""

from __future__ import annotations

import uuid
from datetime import date

from core.repository import BaseRepository
from sqlalchemy import select

from domains.education.models import (
    Assignment,
    Course,
    Exam,
    Instructor,
    University,
)


class UniversityRepository(BaseRepository[University]):
    model = University

    async def list_all(self, *, limit: int = 100, offset: int = 0) -> list[University]:
        result = await self.session.execute(
            select(University).order_by(University.name.asc()).limit(limit).offset(offset)
        )
        return list(result.scalars().all())


class InstructorRepository(BaseRepository[Instructor]):
    model = Instructor

    async def list_all(self, *, limit: int = 100, offset: int = 0) -> list[Instructor]:
        result = await self.session.execute(
            select(Instructor).order_by(Instructor.name.asc()).limit(limit).offset(offset)
        )
        return list(result.scalars().all())


class CourseRepository(BaseRepository[Course]):
    model = Course

    async def list_filtered(
        self, *, term: str | None = None, limit: int = 100, offset: int = 0
    ) -> list[Course]:
        stmt = select(Course)
        if term is not None:
            stmt = stmt.where(Course.term == term)
        stmt = stmt.order_by(Course.code.asc()).limit(limit).offset(offset)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())


class AssignmentRepository(BaseRepository[Assignment]):
    model = Assignment

    async def list_by_course(self, course_id: uuid.UUID) -> list[Assignment]:
        result = await self.session.execute(
            select(Assignment)
            .where(Assignment.course_id == course_id)
            .order_by(Assignment.due_date.is_(None), Assignment.due_date.asc())
        )
        return list(result.scalars().all())

    async def list_with_course(
        self, *, limit: int = 200
    ) -> list[tuple[Assignment, uuid.UUID, str]]:
        """Every assignment with its course id and code, ordered for stable display.

        Used to resolve a component named in free text ("catat nilai tugas 1"),
        which needs the course code to disambiguate and to explain the match.
        """
        result = await self.session.execute(
            select(Assignment, Course.id, Course.code)
            .join(Course, Assignment.course_id == Course.id)
            .order_by(Course.code.asc(), Assignment.title.asc())
            .limit(limit)
        )
        return [(row[0], row[1], row[2]) for row in result.all()]

    async def list_upcoming(
        self, *, today: date, end: date, limit: int = 100
    ) -> list[Assignment]:
        """Ungraded assignments due within the inclusive window."""
        result = await self.session.execute(
            select(Assignment)
            .where(
                Assignment.due_date.is_not(None),
                Assignment.due_date >= today,
                Assignment.due_date <= end,
                Assignment.score.is_(None),
            )
            .order_by(Assignment.due_date.asc())
            .limit(limit)
        )
        return list(result.scalars().all())


class ExamRepository(BaseRepository[Exam]):
    model = Exam

    async def list_by_course(self, course_id: uuid.UUID) -> list[Exam]:
        result = await self.session.execute(
            select(Exam)
            .where(Exam.course_id == course_id)
            .order_by(Exam.exam_date.is_(None), Exam.exam_date.asc())
        )
        return list(result.scalars().all())

    async def list_with_course(
        self, *, limit: int = 200
    ) -> list[tuple[Exam, uuid.UUID, str]]:
        """Every exam with its course id and code (see ``AssignmentRepository``)."""
        result = await self.session.execute(
            select(Exam, Course.id, Course.code)
            .join(Course, Exam.course_id == Course.id)
            .order_by(Course.code.asc(), Exam.title.asc())
            .limit(limit)
        )
        return [(row[0], row[1], row[2]) for row in result.all()]

    async def list_upcoming(
        self, *, today: date, end: date, limit: int = 100
    ) -> list[Exam]:
        """Ungraded exams scheduled within the inclusive window."""
        result = await self.session.execute(
            select(Exam)
            .where(
                Exam.exam_date.is_not(None),
                Exam.exam_date >= today,
                Exam.exam_date <= end,
                Exam.score.is_(None),
            )
            .order_by(Exam.exam_date.asc())
            .limit(limit)
        )
        return list(result.scalars().all())
