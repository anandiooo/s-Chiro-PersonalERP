"""Tests for the Education domain: grade math, deadlines, tools, HTTP."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from core.audit import AuditLog
from domains.education.models import Course, GradeComponentKind
from domains.education.schemas import (
    AssignmentCreate,
    CourseCreate,
    ExamCreate,
    GradeRecord,
)
from domains.education.service import EducationError, EducationService
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from agent.permissions.levels import PermissionDenied, PermissionLevel
from agent.tools.education.tools import (
    CreateAssignmentTool,
    GetUpcomingDeadlinesTool,
    GradeProjectionTool,
    ListCoursesTool,
    RecordGradeTool,
)


async def _audit_actions(session: AsyncSession) -> list[str]:
    result = await session.execute(select(AuditLog.action))
    return list(result.scalars().all())


async def _course(service: EducationService, code: str = "CS101") -> Course:
    return await service.create_course(CourseCreate(code=code, name="Intro", credits=3))


async def test_create_course_persists_and_audits(db_session: AsyncSession) -> None:
    service = EducationService(db_session)
    course = await _course(service)

    assert course.code == "CS101"
    assert course.credits == 3
    assert "education.create_course" in await _audit_actions(db_session)


async def test_course_with_unknown_university_rejected(
    db_session: AsyncSession,
) -> None:
    import uuid

    service = EducationService(db_session)
    with pytest.raises(EducationError):
        await service.create_course(
            CourseCreate(code="X", name="x", university_id=uuid.uuid4())
        )


async def test_get_course_standing_weighted(db_session: AsyncSession) -> None:
    service = EducationService(db_session)
    course = await _course(service)

    # 40% assignment scored 80/100 -> 32 points.
    assignment = await service.create_assignment(
        AssignmentCreate(
            course_id=course.id,
            title="midterm project",
            weight_percent=Decimal("40"),
            max_score=Decimal("100"),
        )
    )
    await service.create_exam(
        ExamCreate(
            course_id=course.id,
            title="final",
            weight_percent=Decimal("60"),
            max_score=Decimal("100"),
        )
    )
    await service.record_grade(
        GradeRecord(
            kind=GradeComponentKind.ASSIGNMENT,
            component_id=assignment.id,
            score=Decimal("80"),
        )
    )

    standing = await service.get_course_standing(course.id)
    assert standing.current_percent == Decimal("32.00")
    assert standing.graded_components == 1
    assert standing.total_components == 2
    assert standing.band == "E"


async def test_grade_projection_math(db_session: AsyncSession) -> None:
    service = EducationService(db_session)
    course = await _course(service)
    assignment = await service.create_assignment(
        AssignmentCreate(
            course_id=course.id,
            title="project",
            weight_percent=Decimal("50"),
            max_score=Decimal("100"),
        )
    )
    await service.create_exam(
        ExamCreate(
            course_id=course.id,
            title="final",
            weight_percent=Decimal("50"),
            max_score=Decimal("100"),
        )
    )
    await service.record_grade(
        GradeRecord(
            kind=GradeComponentKind.ASSIGNMENT,
            component_id=assignment.id,
            score=Decimal("60"),
        )
    )

    # 30 points earned toward 85; the final is worth 50 -> need 110% (impossible).
    projection = await service.calculate_grade_projection(
        course.id, target_percent=Decimal("85")
    )
    assert projection.current_percent == Decimal("30.00")
    assert projection.remaining_weight_percent == Decimal("50.00")
    assert projection.required_remaining_percent == Decimal("110.00")
    assert projection.achievable is False

    # A target of 70 needs (70 - 30) / 50 = 80%.
    reachable = await service.calculate_grade_projection(
        course.id, target_percent=Decimal("70")
    )
    assert reachable.required_remaining_percent == Decimal("80.00")
    assert reachable.achievable is True
    assert reachable.already_achieved is False

    # A target already met needs nothing further.
    met = await service.calculate_grade_projection(
        course.id, target_percent=Decimal("25")
    )
    assert met.already_achieved is True
    assert met.required_remaining_percent == Decimal("0.00")


async def test_grade_projection_with_no_remaining_components(
    db_session: AsyncSession,
) -> None:
    service = EducationService(db_session)
    course = await _course(service)
    assignment = await service.create_assignment(
        AssignmentCreate(
            course_id=course.id,
            title="only component",
            weight_percent=Decimal("100"),
            max_score=Decimal("100"),
        )
    )
    await service.record_grade(
        GradeRecord(
            kind=GradeComponentKind.ASSIGNMENT,
            component_id=assignment.id,
            score=Decimal("90"),
        )
    )

    met = await service.calculate_grade_projection(course.id, target_percent=Decimal("85"))
    assert met.remaining_weight_percent == Decimal("0.00")
    assert met.required_remaining_percent is None
    assert met.already_achieved is True
    assert met.achievable is True

    missed = await service.calculate_grade_projection(
        course.id, target_percent=Decimal("95")
    )
    assert missed.required_remaining_percent is None
    assert missed.achievable is False


async def test_record_grade_rejects_score_above_max(db_session: AsyncSession) -> None:
    service = EducationService(db_session)
    course = await _course(service)
    exam = await service.create_exam(
        ExamCreate(
            course_id=course.id,
            title="final",
            weight_percent=Decimal("100"),
            max_score=Decimal("50"),
        )
    )
    with pytest.raises(EducationError, match="exceeds max_score"):
        await service.record_grade(
            GradeRecord(
                kind=GradeComponentKind.EXAM,
                component_id=exam.id,
                score=Decimal("60"),
            )
        )


async def test_record_grade_unknown_component_rejected(
    db_session: AsyncSession,
) -> None:
    import uuid

    service = EducationService(db_session)
    with pytest.raises(EducationError, match="not found"):
        await service.record_grade(
            GradeRecord(
                kind=GradeComponentKind.ASSIGNMENT,
                component_id=uuid.uuid4(),
                score=Decimal("10"),
            )
        )


async def test_upcoming_deadlines_window_and_sorting(
    db_session: AsyncSession,
) -> None:
    service = EducationService(db_session)
    today = date.today()
    course = await _course(service)

    await service.create_assignment(
        AssignmentCreate(
            course_id=course.id,
            title="later",
            due_date=today + timedelta(days=5),
            weight_percent=Decimal("20"),
        )
    )
    await service.create_assignment(
        AssignmentCreate(
            course_id=course.id,
            title="sooner",
            due_date=today + timedelta(days=1),
            weight_percent=Decimal("20"),
        )
    )
    await service.create_exam(
        ExamCreate(
            course_id=course.id,
            title="midterm",
            exam_date=today + timedelta(days=2),
            weight_percent=Decimal("30"),
        )
    )
    # Outside the window.
    await service.create_assignment(
        AssignmentCreate(
            course_id=course.id,
            title="far away",
            due_date=today + timedelta(days=60),
            weight_percent=Decimal("10"),
        )
    )

    deadlines = await service.get_upcoming_academic_deadlines(days=7, today=today)
    assert [d.title for d in deadlines] == ["sooner", "midterm", "later"]
    assert [d.kind for d in deadlines] == [
        GradeComponentKind.ASSIGNMENT,
        GradeComponentKind.EXAM,
        GradeComponentKind.ASSIGNMENT,
    ]

    with pytest.raises(EducationError):
        await service.get_upcoming_academic_deadlines(days=-1, today=today)


async def test_graded_components_drop_off_the_deadline_list(
    db_session: AsyncSession,
) -> None:
    service = EducationService(db_session)
    today = date.today()
    course = await _course(service)
    assignment = await service.create_assignment(
        AssignmentCreate(
            course_id=course.id,
            title="done already",
            due_date=today + timedelta(days=2),
            weight_percent=Decimal("20"),
        )
    )
    await service.record_grade(
        GradeRecord(
            kind=GradeComponentKind.ASSIGNMENT,
            component_id=assignment.id,
            score=Decimal("100"),
        )
    )
    assert await service.get_upcoming_academic_deadlines(days=7, today=today) == []


# ---- Agent tools ----
async def test_create_assignment_tool_requires_approval(
    db_session: AsyncSession,
) -> None:
    course = await _course(EducationService(db_session))
    tool = CreateAssignmentTool(db_session)
    with pytest.raises(PermissionDenied):
        await tool.run(
            {
                "course_id": str(course.id),
                "title": "hw1",
                "weight_percent": 20,
            },
            granted=PermissionLevel.EXECUTE,
            approved=False,
        )


async def test_list_courses_tool_is_read_only(db_session: AsyncSession) -> None:
    await _course(EducationService(db_session))
    tool = ListCoursesTool(db_session)
    result = await tool.run({}, granted=PermissionLevel.READ)
    assert result["count"] == 1
    assert result["courses"][0]["code"] == "CS101"


async def test_record_grade_tool_and_projection_tool(db_session: AsyncSession) -> None:
    service = EducationService(db_session)
    course = await _course(service)
    exam = await service.create_exam(
        ExamCreate(
            course_id=course.id,
            title="final",
            weight_percent=Decimal("100"),
            max_score=Decimal("100"),
        )
    )

    record = RecordGradeTool(db_session)
    with pytest.raises(PermissionDenied):
        await record.run(
            {"kind": "exam", "component_id": str(exam.id), "score": 90},
            granted=PermissionLevel.READ,
            approved=True,
        )
    graded = await record.run(
        {"kind": "exam", "component_id": str(exam.id), "score": 90},
        granted=PermissionLevel.EXECUTE,
        approved=True,
    )
    assert graded["score"] == "90.00"

    projection = await GradeProjectionTool(db_session).run(
        {"course_id": str(course.id), "target_percent": 95},
        granted=PermissionLevel.READ,
    )
    assert projection["current_percent"] == "90.00"
    assert projection["remaining_weight_percent"] == "0.00"
    assert projection["achievable"] is False


async def test_deadlines_tool_compacts_output(db_session: AsyncSession) -> None:
    service = EducationService(db_session)
    course = await _course(service)
    await service.create_assignment(
        AssignmentCreate(
            course_id=course.id,
            title="hw1",
            due_date=date.today(),
            weight_percent=Decimal("10"),
        )
    )
    result = await GetUpcomingDeadlinesTool(db_session).run(
        {"days": 1}, granted=PermissionLevel.READ
    )
    assert result["count"] == 1
    assert result["deadlines"][0]["course_code"] == "CS101"
    assert set(result["deadlines"][0]) == {
        "kind",
        "component_id",
        "course_code",
        "title",
        "due_date",
        "weight_percent",
    }


# ---- HTTP ----
async def test_education_http_flow(client: AsyncClient) -> None:
    course = (
        await client.post(
            "/api/v1/education/courses",
            json={"code": "CS101", "name": "Intro", "credits": 3, "term": "2026-1"},
        )
    ).json()
    assert course["code"] == "CS101"

    assignment = await client.post(
        "/api/v1/education/assignments",
        json={
            "course_id": course["id"],
            "title": "hw1",
            "due_date": date.today().isoformat(),
            "weight_percent": "50",
        },
    )
    assert assignment.status_code == 201

    graded = await client.post(
        "/api/v1/education/grades",
        json={
            "kind": "assignment",
            "component_id": assignment.json()["id"],
            "score": "80",
        },
    )
    assert graded.status_code == 200
    assert graded.json()["score"] == "80.00"

    # A second, still-ungraded component (50% of the grade) so the projection has
    # something left to reason about.
    exam = await client.post(
        "/api/v1/education/exams",
        json={
            "course_id": course["id"],
            "title": "final",
            "exam_date": date.today().isoformat(),
            "weight_percent": "50",
        },
    )
    assert exam.status_code == 201

    standing = await client.get(f"/api/v1/education/courses/{course['id']}/standing")
    assert standing.json()["current_percent"] == "40.00"

    # 40 points earned toward 90, with 50% of the grade still open -> 100% needed.
    projection = await client.get(
        f"/api/v1/education/courses/{course['id']}/projection",
        params={"target_percent": 90},
    )
    assert projection.json()["required_remaining_percent"] == "100.00"

    deadlines = await client.get("/api/v1/education/deadlines", params={"days": 7})
    assert deadlines.status_code == 200
    # The assignment is graded, but the exam is still pending.
    assert [d["title"] for d in deadlines.json()] == ["final"]


async def test_education_http_errors(client: AsyncClient) -> None:
    missing = "00000000-0000-0000-0000-000000000000"
    assert (await client.get(f"/api/v1/education/courses/{missing}")).status_code == 404
    assert (
        await client.post(
            "/api/v1/education/courses", json={"code": "X", "name": "x", "credits": 0}
        )
    ).status_code == 422
    assert (
        await client.post(
            "/api/v1/education/assignments", json={"title": "no course", "weight_percent": "10"}
        )
    ).status_code == 422
