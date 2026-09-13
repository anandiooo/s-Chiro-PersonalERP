"""Recording a grade by talking to Chiro: "catat nilai UTS 85".

``education.record_grade`` existed, was tested, and the API could call it -- but
the deterministic planner had no route to it, so the only way a chat user could
ever reach it was the LLM fallback (spec RULE 5 wants the common cases in code).
These tests pin the route, and just as importantly the places it refuses to
guess: an unmatched component or a missing score becomes a question, never a
score filed against an arbitrary assignment.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from apps.agent.graph import AgentRunner, build_context
from core.audit import AuditLog
from domains.education.models import Assignment, Course, Exam
from domains.education.schemas import AssignmentCreate, CourseCreate, ExamCreate
from domains.education.service import EducationService
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from agent.permissions.levels import PermissionLevel
from agent.planner.extraction import parse_grade_score
from agent.planner.intent import Intent, classify_intent
from agent.planner.planner import ComponentRef, PlannerFacts, build_plan

# --------------------------------------------------------------------------
# Classification and extraction (pure)
# --------------------------------------------------------------------------


def test_recording_a_grade_is_its_own_intent() -> None:
    assert classify_intent("catat nilai UTS 85").intent is Intent.RECORD_GRADE
    assert classify_intent("input skor tugas 1 = 90").intent is Intent.RECORD_GRADE
    assert classify_intent("record score 78 for the final").intent is Intent.RECORD_GRADE


def test_asking_for_a_grade_forecast_is_still_a_projection() -> None:
    """The recording rule must not swallow the projection question."""
    assert (
        classify_intent("nilai gue butuh berapa buat A?").intent
        is Intent.GRADE_PROJECTION
    )
    assert classify_intent("berapa IPK gue").intent is Intent.GRADE_PROJECTION


def test_valuing_belongings_is_not_recording_a_grade() -> None:
    assert classify_intent("catat nilai barang gue").intent is not Intent.RECORD_GRADE


def test_parse_grade_score_accepts_signposted_numbers() -> None:
    assert parse_grade_score("catat nilai 85") == Decimal("85")
    assert parse_grade_score("input skor: 90") == Decimal("90")
    assert parse_grade_score("record score = 78") == Decimal("78")
    assert parse_grade_score("nilai tugas 1 85/100") == Decimal("85")
    assert parse_grade_score("aljabar dapat 72") == Decimal("72")


def test_parse_grade_score_refuses_a_bare_number() -> None:
    """A number next to a component title is part of the title, not a score."""
    assert parse_grade_score("catat nilai tugas 1") is None
    assert parse_grade_score("catat nilai") is None
    assert parse_grade_score("") is None


def test_bare_numbers_are_only_read_from_stripped_text() -> None:
    """The second pass exists for text whose names have been lifted out."""
    assert parse_grade_score("catat nilai   85", allow_bare=True) == Decimal("85")
    # Still not a number sandwiched inside a longer token like a date.
    assert parse_grade_score("catat nilai 2026-01-05", allow_bare=True) is None


# --------------------------------------------------------------------------
# Planning against known components (pure)
# --------------------------------------------------------------------------


def _component(
    title: str, *, kind: str = "assignment", code: str = "CS101"
) -> ComponentRef:
    return (uuid.uuid4(), kind, uuid.uuid4(), code, title)


def _facts(*components: ComponentRef) -> PlannerFacts:
    courses = tuple(
        {(c[2], c[3], "Intro") for c in components}  # (id, code, name)
    )
    return PlannerFacts(
        courses=courses, components=components, today=date(2026, 9, 14)
    )


def _plan(text: str, facts: PlannerFacts):  # type: ignore[no-untyped-def]
    return build_plan(classify_intent(text), text, facts)


def test_plan_records_a_score_against_the_named_component() -> None:
    uts = _component("UTS", kind="exam")
    plan = _plan("catat nilai UTS 85", _facts(uts))

    assert plan.clarification is None
    assert len(plan.calls) == 1
    call = plan.calls[0]
    assert call.tool == "education.record_grade"
    assert call.arguments == {
        "kind": "exam",
        "component_id": str(uts[0]),
        "score": "85",
    }


def test_plan_reads_the_kind_from_the_component_not_the_wording() -> None:
    """The component knows whether it is an assignment or an exam."""
    assignment = _component("Tugas 1")
    plan = _plan("catat nilai tugas 1 = 90", _facts(assignment))

    assert plan.calls[0].arguments["kind"] == "assignment"
    assert plan.calls[0].arguments["component_id"] == str(assignment[0])


def test_plan_asks_which_component_instead_of_picking_one() -> None:
    plan = _plan("catat nilai 85", _facts(_component("UTS"), _component("Tugas 1")))

    assert plan.calls == ()
    assert plan.clarification is not None
    # Naming the candidates is what makes the question answerable.
    assert "UTS" in plan.clarification
    assert "Tugas 1" in plan.clarification


def test_plan_asks_for_the_score_when_only_the_component_is_clear() -> None:
    plan = _plan("catat nilai UTS", _facts(_component("UTS")))

    assert plan.calls == ()
    assert plan.clarification is not None
    assert "berapa nilai" in plan.clarification.lower()


def test_plan_says_so_when_no_components_exist_yet() -> None:
    plan = _plan("catat nilai UTS 85", PlannerFacts(today=date(2026, 9, 14)))

    assert plan.calls == ()
    assert plan.clarification is not None
    assert "belum ada" in plan.clarification.lower()


def test_plan_lets_a_course_code_disambiguate_a_repeated_title() -> None:
    """Two courses can both have a "UTS"; naming the course picks the right one."""
    aljabar = _component("UTS", kind="exam", code="MA201")
    fisika = _component("UTS", kind="exam", code="PH101")
    facts = _facts(aljabar, fisika)

    plan = _plan("catat nilai UTS PH101 80", facts)

    assert plan.calls[0].arguments["component_id"] == str(fisika[0])


# --------------------------------------------------------------------------
# Through the real pipeline
# --------------------------------------------------------------------------


async def _course_with_exam(
    session: AsyncSession, *, code: str = "CS101", title: str = "UTS"
) -> tuple[Course, Exam]:
    service = EducationService(session)
    course = await service.create_course(
        CourseCreate(code=code, name="Intro to CS", credits=3)
    )
    exam = await service.create_exam(
        ExamCreate(course_id=course.id, title=title, weight_percent=Decimal("40"))
    )
    return course, exam


async def test_chat_can_record_a_grade_end_to_end(db_session: AsyncSession) -> None:
    _, exam = await _course_with_exam(db_session)

    state = await AgentRunner(
        build_context(db_session, granted=PermissionLevel.EXECUTE, approved=True)
    ).run("catat nilai UTS 85")

    assert state.intent.value == "record_grade"
    assert state.selected_tools == ["education.record_grade"]
    assert all(result.verified for result in state.tool_results)
    assert "85" in (state.final_response or "")

    await db_session.refresh(exam)
    assert exam.score == Decimal("85.00")
    assert "education.record_grade" in (
        await db_session.execute(select(AuditLog.action))
    ).scalars().all()


async def test_recorded_grade_requires_approval_like_any_write(
    db_session: AsyncSession,
) -> None:
    _, exam = await _course_with_exam(db_session)

    state = await AgentRunner(
        build_context(db_session, granted=PermissionLevel.EXECUTE, approved=False)
    ).run("catat nilai UTS 85")

    assert state.tool_results == []
    assert state.pending_approval[0]["tool"] == "education.record_grade"
    await db_session.refresh(exam)
    assert exam.score is None


async def test_a_score_above_the_maximum_is_reported_as_a_failure(
    db_session: AsyncSession,
) -> None:
    """The service rejects it; the agent must say so rather than claim success."""
    service = EducationService(db_session)
    course = await service.create_course(
        CourseCreate(code="CS101", name="Intro", credits=3)
    )
    await service.create_assignment(
        AssignmentCreate(
            course_id=course.id,
            title="Tugas 1",
            weight_percent=Decimal("20"),
            max_score=Decimal("100"),
        )
    )

    state = await AgentRunner(
        build_context(db_session, granted=PermissionLevel.EXECUTE, approved=True)
    ).run("catat nilai tugas 1 = 150")

    assert state.tool_results[0].success is False
    assert "gagal" in (state.final_response or "").lower()

    assignments = (
        (await db_session.execute(select(Assignment))).scalars().all()
    )
    assert assignments[0].score is None
