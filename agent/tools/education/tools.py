"""Education agent tools (Phase 2).

Concrete ``Tool`` subclasses that call ``EducationService`` -- never repositories
or SQL (spec RULES 2, 6). Grade projection is computed deterministically by the
service, so the model only has to phrase the answer (spec RULES 5, 24).

Spec reference: sections 7.4, 12, 13.
"""

from __future__ import annotations

import uuid
from datetime import date as date_type
from decimal import Decimal
from typing import Any

from domains.education.models import GradeComponentKind
from domains.education.schemas import (
    AssignmentCreate,
    CourseCreate,
    ExamCreate,
    GradeRecord,
)
from domains.education.service import EducationService
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from agent.permissions.levels import PermissionLevel
from agent.tools.base import Tool


def course_dict(course: Any) -> dict[str, Any]:
    """Compact representation of a course."""
    return {
        "id": str(course.id),
        "code": course.code,
        "name": course.name,
        "term": course.term,
        "credits": course.credits,
    }


def assignment_dict(assignment: Any) -> dict[str, Any]:
    """Compact representation of an assignment."""
    return {
        "id": str(assignment.id),
        "course_id": str(assignment.course_id),
        "title": assignment.title,
        "due_date": assignment.due_date.isoformat() if assignment.due_date else None,
        "weight_percent": str(assignment.weight_percent),
        "score": str(assignment.score) if assignment.score is not None else None,
        "max_score": str(assignment.max_score),
    }


def exam_dict(exam: Any) -> dict[str, Any]:
    """Compact representation of an exam."""
    return {
        "id": str(exam.id),
        "course_id": str(exam.course_id),
        "title": exam.title,
        "exam_date": exam.exam_date.isoformat() if exam.exam_date else None,
        "weight_percent": str(exam.weight_percent),
        "score": str(exam.score) if exam.score is not None else None,
        "max_score": str(exam.max_score),
    }


class CreateCourseArgs(BaseModel):
    """Input schema for education.create_course."""

    code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=160)
    term: str | None = Field(default=None, max_length=40)
    credits: int = Field(default=3, gt=0, le=60)


class CreateCourseTool(Tool[CreateCourseArgs]):
    name = "education.create_course"
    description = "Create a course with a code, name, term and credit count."
    input_model = CreateCourseArgs
    permission_level = PermissionLevel.EXECUTE

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = EducationService(session, source=source)

    async def _run(self, args: CreateCourseArgs) -> dict[str, Any]:
        course = await self._service.create_course(
            CourseCreate(
                code=args.code,
                name=args.name,
                term=args.term,
                credits=args.credits,
            )
        )
        return {"success": True, **course_dict(course)}


class ListCoursesArgs(BaseModel):
    """Input schema for education.list_courses."""

    term: str | None = Field(default=None, max_length=40)
    limit: int = Field(default=20, ge=1, le=100)


class ListCoursesTool(Tool[ListCoursesArgs]):
    name = "education.list_courses"
    description = "List courses, optionally filtered by term."
    input_model = ListCoursesArgs
    permission_level = PermissionLevel.READ

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = EducationService(session, source=source)

    async def _run(self, args: ListCoursesArgs) -> dict[str, Any]:
        courses = await self._service.list_courses(term=args.term, limit=args.limit)
        return {
            "success": True,
            "count": len(courses),
            "courses": [course_dict(c) for c in courses],
        }


class GetCourseArgs(BaseModel):
    """Input schema for education.get_course."""

    course_id: uuid.UUID


class GetCourseTool(Tool[GetCourseArgs]):
    name = "education.get_course"
    description = (
        "Fetch one course with its current standing, graded components and exams."
    )
    input_model = GetCourseArgs
    permission_level = PermissionLevel.READ

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = EducationService(session, source=source)

    async def _run(self, args: GetCourseArgs) -> dict[str, Any]:
        course = await self._service.get_course(args.course_id)
        standing = await self._service.get_course_standing(args.course_id)
        assignments = await self._service.list_assignments(args.course_id)
        exams = await self._service.list_exams(args.course_id)
        return {
            "success": True,
            **course_dict(course),
            "current_percent": str(standing.current_percent),
            "band": standing.band,
            "assignments": [assignment_dict(a) for a in assignments],
            "exams": [exam_dict(e) for e in exams],
        }


class CreateAssignmentArgs(BaseModel):
    """Input schema for education.create_assignment."""

    course_id: uuid.UUID
    title: str = Field(min_length=1, max_length=200)
    due_date: date_type | None = None
    weight_percent: Decimal = Field(gt=0, le=100)
    max_score: Decimal = Field(default=Decimal("100"), gt=0)


class CreateAssignmentTool(Tool[CreateAssignmentArgs]):
    name = "education.create_assignment"
    description = "Add a graded assignment to a course, with its due date and weight."
    input_model = CreateAssignmentArgs
    permission_level = PermissionLevel.EXECUTE

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = EducationService(session, source=source)

    async def _run(self, args: CreateAssignmentArgs) -> dict[str, Any]:
        assignment = await self._service.create_assignment(
            AssignmentCreate(
                course_id=args.course_id,
                title=args.title,
                due_date=args.due_date,
                weight_percent=args.weight_percent,
                max_score=args.max_score,
            )
        )
        return {"success": True, **assignment_dict(assignment)}


class CreateExamArgs(BaseModel):
    """Input schema for education.create_exam."""

    course_id: uuid.UUID
    title: str = Field(min_length=1, max_length=200)
    exam_date: date_type | None = None
    weight_percent: Decimal = Field(gt=0, le=100)
    max_score: Decimal = Field(default=Decimal("100"), gt=0)


class CreateExamTool(Tool[CreateExamArgs]):
    name = "education.create_exam"
    description = "Schedule a graded exam for a course, with its date and weight."
    input_model = CreateExamArgs
    permission_level = PermissionLevel.EXECUTE

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = EducationService(session, source=source)

    async def _run(self, args: CreateExamArgs) -> dict[str, Any]:
        exam = await self._service.create_exam(
            ExamCreate(
                course_id=args.course_id,
                title=args.title,
                exam_date=args.exam_date,
                weight_percent=args.weight_percent,
                max_score=args.max_score,
            )
        )
        return {"success": True, **exam_dict(exam)}


class ListAssignmentsArgs(BaseModel):
    """Input schema for education.list_assignments."""

    course_id: uuid.UUID


class ListAssignmentsTool(Tool[ListAssignmentsArgs]):
    name = "education.list_assignments"
    description = "List a course's assignments with due dates, weights and scores."
    input_model = ListAssignmentsArgs
    permission_level = PermissionLevel.READ

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = EducationService(session, source=source)

    async def _run(self, args: ListAssignmentsArgs) -> dict[str, Any]:
        assignments = await self._service.list_assignments(args.course_id)
        return {
            "success": True,
            "count": len(assignments),
            "assignments": [assignment_dict(a) for a in assignments],
        }


class GetUpcomingDeadlinesArgs(BaseModel):
    """Input schema for education.get_upcoming_academic_deadlines."""

    days: int = Field(default=7, ge=0, le=365)


class GetUpcomingDeadlinesTool(Tool[GetUpcomingDeadlinesArgs]):
    name = "education.get_upcoming_academic_deadlines"
    description = (
        "List ungraded assignments and exams due within the next N days "
        "(default 7), sorted by date."
    )
    input_model = GetUpcomingDeadlinesArgs
    permission_level = PermissionLevel.READ

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = EducationService(session, source=source)

    async def _run(self, args: GetUpcomingDeadlinesArgs) -> dict[str, Any]:
        deadlines = await self._service.get_upcoming_academic_deadlines(days=args.days)
        return {
            "success": True,
            "count": len(deadlines),
            "days": args.days,
            "deadlines": [
                {
                    "kind": d.kind.value,
                    "component_id": str(d.component_id),
                    "course_code": d.course_code,
                    "title": d.title,
                    "due_date": d.due_date.isoformat(),
                    "weight_percent": str(d.weight_percent),
                }
                for d in deadlines
            ],
        }


class RecordGradeArgs(BaseModel):
    """Input schema for education.record_grade."""

    kind: GradeComponentKind
    component_id: uuid.UUID
    score: Decimal = Field(ge=0)


class RecordGradeTool(Tool[RecordGradeArgs]):
    name = "education.record_grade"
    description = "Record the score for one assignment or exam."
    input_model = RecordGradeArgs
    permission_level = PermissionLevel.EXECUTE

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = EducationService(session, source=source)

    async def _run(self, args: RecordGradeArgs) -> dict[str, Any]:
        component = await self._service.record_grade(
            GradeRecord(
                kind=args.kind, component_id=args.component_id, score=args.score
            )
        )
        return {
            "success": True,
            "kind": args.kind.value,
            "component_id": str(component.id),
            "title": component.title,
            "score": str(component.score),
            "max_score": str(component.max_score),
        }


class GradeProjectionArgs(BaseModel):
    """Input schema for education.calculate_grade_projection."""

    course_id: uuid.UUID
    target_percent: Decimal = Field(default=Decimal("85"), ge=0, le=100)


class GradeProjectionTool(Tool[GradeProjectionArgs]):
    name = "education.calculate_grade_projection"
    description = (
        "Compute deterministically what average is needed on the remaining "
        "graded components to reach a target course percentage."
    )
    input_model = GradeProjectionArgs
    permission_level = PermissionLevel.READ

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = EducationService(session, source=source)

    async def _run(self, args: GradeProjectionArgs) -> dict[str, Any]:
        projection = await self._service.calculate_grade_projection(
            args.course_id, target_percent=args.target_percent
        )
        return {
            "success": True,
            "course_id": str(projection.course_id),
            "course_code": projection.course_code,
            "target_percent": str(projection.target_percent),
            "current_percent": str(projection.current_percent),
            "remaining_weight_percent": str(projection.remaining_weight_percent),
            "required_remaining_percent": (
                str(projection.required_remaining_percent)
                if projection.required_remaining_percent is not None
                else None
            ),
            "achievable": projection.achievable,
            "already_achieved": projection.already_achieved,
        }
