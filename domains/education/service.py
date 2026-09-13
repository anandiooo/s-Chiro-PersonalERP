"""Education service -- business logic (Phase 2).

The interesting part is grade arithmetic, and it is deliberately DETERMINISTIC:
grade projection is plain Python over ``Decimal`` values, never an LLM
calculation (spec RULES 5 and 24). The LLM's job is only to phrase the result.

Grade model
-----------
Each assignment/exam carries a ``weight_percent`` (its share of the final grade)
and an optional ``score`` out of ``max_score``. A component contributes
``weight_percent * score / max_score`` percentage points to the final grade, so
the sum over graded components is the current standing without any averaging
guesswork. The remaining components' weights sum to the still-open share.

Spec reference: sections 7.4, 9, 14, 15.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from core.audit import write_audit
from sqlalchemy.ext.asyncio import AsyncSession

from domains.education.models import (
    Assignment,
    Course,
    Exam,
    GradeComponentKind,
    Instructor,
    University,
)
from domains.education.repository import (
    AssignmentRepository,
    CourseRepository,
    ExamRepository,
    InstructorRepository,
    UniversityRepository,
)
from domains.education.schemas import (
    AssignmentCreate,
    CourseCreate,
    CourseProjection,
    CourseStanding,
    DeadlineRead,
    ExamCreate,
    GradeRecord,
    InstructorCreate,
    UniversityCreate,
)

_CENTS = Decimal("0.01")
_ZERO = Decimal("0.00")
_HUNDRED = Decimal("100")

# Letter bands applied to the current standing (spec 7.4 "courses at risk").
_BANDS: tuple[tuple[Decimal, str], ...] = (
    (Decimal("85"), "A"),
    (Decimal("80"), "A-"),
    (Decimal("75"), "B+"),
    (Decimal("70"), "B"),
    (Decimal("65"), "B-"),
    (Decimal("60"), "C"),
    (Decimal("50"), "D"),
    (_ZERO, "E"),
)


def _pct(value: Decimal) -> Decimal:
    """Normalize a percentage to 2 decimal places (dialect-independent)."""
    return Decimal(value).quantize(_CENTS, rounding=ROUND_HALF_UP)


def _normalize(value: Any) -> Any:
    """Normalize a value for comparison (enums -> their stored value)."""
    return value.value if hasattr(value, "value") else value


class EducationError(Exception):
    """Domain error for invalid education operations."""


class EducationService:
    """Coordinates education repositories, grade math, audit and verification."""

    def __init__(self, session: AsyncSession, *, source: str = "api") -> None:
        self.session = session
        self.source = source
        self.universities = UniversityRepository(session)
        self.instructors = InstructorRepository(session)
        self.courses = CourseRepository(session)
        self.assignments = AssignmentRepository(session)
        self.exams = ExamRepository(session)

    # ---- Reads ----
    async def get_course(self, course_id: uuid.UUID) -> Course:
        course = await self.courses.get(course_id)
        if course is None:
            raise EducationError(f"course not found: {course_id}")
        return course

    async def list_courses(
        self, *, term: str | None = None, limit: int = 100, offset: int = 0
    ) -> list[Course]:
        return await self.courses.list_filtered(term=term, limit=limit, offset=offset)

    async def list_universities(self) -> list[University]:
        return await self.universities.list_all()

    async def list_instructors(self) -> list[Instructor]:
        return await self.instructors.list_all()

    async def list_assignments(self, course_id: uuid.UUID) -> list[Assignment]:
        await self.get_course(course_id)
        return await self.assignments.list_by_course(course_id)

    async def list_exams(self, course_id: uuid.UUID) -> list[Exam]:
        await self.get_course(course_id)
        return await self.exams.list_by_course(course_id)

    async def get_upcoming_academic_deadlines(
        self, *, days: int = 7, today: date | None = None, limit: int = 100
    ) -> list[DeadlineRead]:
        """Ungraded assignments and exams due within the window, date-sorted.

        Both halves are filtered in SQL; merging is a small in-Python step.
        """
        if days < 0:
            raise EducationError("days must not be negative")
        today = today or date.today()
        end = today + timedelta(days=days)

        courses = {c.id: c for c in await self.courses.list_filtered(limit=500)}
        deadlines: list[DeadlineRead] = []

        for assignment in await self.assignments.list_upcoming(
            today=today, end=end, limit=limit
        ):
            course = courses.get(assignment.course_id)
            if assignment.due_date is None or course is None:  # pragma: no cover
                continue
            deadlines.append(
                DeadlineRead(
                    kind=GradeComponentKind.ASSIGNMENT,
                    component_id=assignment.id,
                    course_id=course.id,
                    course_code=course.code,
                    title=assignment.title,
                    due_date=assignment.due_date,
                    weight_percent=assignment.weight_percent,
                )
            )

        for exam in await self.exams.list_upcoming(today=today, end=end, limit=limit):
            course = courses.get(exam.course_id)
            if exam.exam_date is None or course is None:  # pragma: no cover
                continue
            deadlines.append(
                DeadlineRead(
                    kind=GradeComponentKind.EXAM,
                    component_id=exam.id,
                    course_id=course.id,
                    course_code=course.code,
                    title=exam.title,
                    due_date=exam.exam_date,
                    weight_percent=exam.weight_percent,
                )
            )

        deadlines.sort(key=lambda d: (d.due_date, d.course_code, d.title))
        return deadlines[:limit]

    async def _components(self, course_id: uuid.UUID) -> list[dict[str, Any]]:
        """Uniform view over a course's assignments and exams."""
        components: list[dict[str, Any]] = [
            {
                "kind": GradeComponentKind.ASSIGNMENT,
                "id": a.id,
                "title": a.title,
                "weight": Decimal(a.weight_percent),
                "max_score": Decimal(a.max_score),
                "score": None if a.score is None else Decimal(a.score),
            }
            for a in await self.assignments.list_by_course(course_id)
        ]
        components.extend(
            {
                "kind": GradeComponentKind.EXAM,
                "id": e.id,
                "title": e.title,
                "weight": Decimal(e.weight_percent),
                "max_score": Decimal(e.max_score),
                "score": None if e.score is None else Decimal(e.score),
            }
            for e in await self.exams.list_by_course(course_id)
        )
        return components

    @staticmethod
    def _current_percent(components: list[dict[str, Any]]) -> Decimal:
        """Sum of weighted contributions from graded components."""
        earned = _ZERO
        for component in components:
            if component["score"] is None:
                continue
            earned += component["weight"] * component["score"] / component["max_score"]
        return _pct(earned)

    async def get_course_standing(self, course_id: uuid.UUID) -> CourseStanding:
        """Current weighted standing plus a letter band (deterministic)."""
        course = await self.get_course(course_id)
        components = await self._components(course_id)
        current = self._current_percent(components)
        graded = sum(1 for c in components if c["score"] is not None)
        band = next(label for threshold, label in _BANDS if current >= threshold)
        return CourseStanding(
            course_id=course.id,
            course_code=course.code,
            course_name=course.name,
            credits=course.credits,
            current_percent=current,
            band=band,
            graded_components=graded,
            total_components=len(components),
        )

    async def calculate_grade_projection(
        self, course_id: uuid.UUID, *, target_percent: Decimal
    ) -> CourseProjection:
        """What average is needed on the remaining components to hit ``target``.

        ``required_remaining`` solves
        ``earned + remaining_weight * (required/100) = target``.

        Edge cases, all reported explicitly rather than raised:
        - no remaining components and already at/above target -> achieved;
        - no remaining components and below target -> unreachable;
        - required above 100 -> mathematically impossible.
        """
        if target_percent < 0 or target_percent > _HUNDRED:
            raise EducationError("target_percent must be between 0 and 100")

        course = await self.get_course(course_id)
        components = await self._components(course_id)
        earned = self._current_percent(components)
        remaining_weight = _pct(
            sum((c["weight"] for c in components if c["score"] is None), _ZERO)
        )
        graded_weight = _pct(
            sum((c["weight"] for c in components if c["score"] is not None), _ZERO)
        )
        target = _pct(target_percent)
        already_achieved = earned >= target

        if remaining_weight == 0:
            return CourseProjection(
                course_id=course.id,
                course_code=course.code,
                target_percent=target,
                current_percent=earned,
                remaining_weight_percent=_ZERO,
                graded_weight_percent=graded_weight,
                required_remaining_percent=None,
                achievable=already_achieved,
                already_achieved=already_achieved,
            )

        required = _pct((target - earned) / remaining_weight * _HUNDRED)
        return CourseProjection(
            course_id=course.id,
            course_code=course.code,
            target_percent=target,
            current_percent=earned,
            remaining_weight_percent=remaining_weight,
            graded_weight_percent=graded_weight,
            required_remaining_percent=max(required, _ZERO),
            achievable=required <= _HUNDRED,
            already_achieved=already_achieved,
        )

    # ---- Writes ----
    async def create_university(self, data: UniversityCreate) -> University:
        university = University(name=data.name, country=data.country)
        await self.universities.add(university)
        await write_audit(
            self.session,
            action="education.create_university",
            source=self.source,
            entity_type="university",
            entity_id=university.id,
            arguments=data.model_dump(mode="json"),
            result={"university_id": str(university.id), "name": university.name},
        )
        return university

    async def create_instructor(self, data: InstructorCreate) -> Instructor:
        instructor = Instructor(
            name=data.name, email=data.email, university_id=data.university_id
        )
        await self.instructors.add(instructor)
        await write_audit(
            self.session,
            action="education.create_instructor",
            source=self.source,
            entity_type="instructor",
            entity_id=instructor.id,
            arguments=data.model_dump(mode="json"),
            result={"instructor_id": str(instructor.id), "name": instructor.name},
        )
        return instructor

    async def create_course(self, data: CourseCreate) -> Course:
        if (
            data.university_id is not None
            and await self.universities.get(data.university_id) is None
        ):
            raise EducationError(f"university not found: {data.university_id}")
        if (
            data.instructor_id is not None
            and await self.instructors.get(data.instructor_id) is None
        ):
            raise EducationError(f"instructor not found: {data.instructor_id}")

        course = Course(
            code=data.code,
            name=data.name,
            term=data.term,
            credits=data.credits,
            score_scale_max=_HUNDRED,
            university_id=data.university_id,
            instructor_id=data.instructor_id,
            extra_data={},
        )
        await self.courses.add(course)
        return await self._verify_and_audit(
            course,
            action="education.create_course",
            arguments=data.model_dump(mode="json"),
            expected={
                "code": data.code,
                "name": data.name,
                "credits": data.credits,
                "term": data.term,
            },
            changed={"code": data.code, "credits": data.credits},
            entity_type="course",
        )

    async def create_assignment(self, data: AssignmentCreate) -> Assignment:
        await self.get_course(data.course_id)
        component = Assignment(
            course_id=data.course_id,
            title=data.title,
            description=data.description,
            due_date=data.due_date,
            weight_percent=_pct(data.weight_percent),
            max_score=_pct(data.max_score),
            score=None,
            submitted_at=None,
        )
        await self.assignments.add(component)
        return await self._verify_and_audit(
            component,
            action="education.create_assignment",
            arguments=data.model_dump(mode="json"),
            expected={
                "title": data.title,
                "course_id": data.course_id,
                "weight_percent": _pct(data.weight_percent),
            },
            changed={"title": data.title},
            entity_type="assignment",
        )

    async def create_exam(self, data: ExamCreate) -> Exam:
        await self.get_course(data.course_id)
        component = Exam(
            course_id=data.course_id,
            title=data.title,
            exam_date=data.exam_date,
            weight_percent=_pct(data.weight_percent),
            max_score=_pct(data.max_score),
            score=None,
        )
        await self.exams.add(component)
        return await self._verify_and_audit(
            component,
            action="education.create_exam",
            arguments=data.model_dump(mode="json"),
            expected={
                "title": data.title,
                "course_id": data.course_id,
                "weight_percent": _pct(data.weight_percent),
            },
            changed={"title": data.title},
            entity_type="exam",
        )

    async def record_grade(self, data: GradeRecord) -> Assignment | Exam:
        """Record a score on an assignment or exam, then verify and audit it."""
        if data.kind is GradeComponentKind.ASSIGNMENT:
            component: Assignment | Exam | None = await self.assignments.get(
                data.component_id
            )
        else:
            component = await self.exams.get(data.component_id)
        if component is None:
            raise EducationError(
                f"{data.kind.value} not found: {data.component_id}"
            )
        max_score = Decimal(component.max_score)
        if data.score > max_score:
            raise EducationError(
                f"score {data.score} exceeds max_score {max_score} for "
                f"'{component.title}'"
            )

        # ``isinstance`` narrows the union, so the assignment-only field stays
        # type-safe (the request's ``kind`` cannot narrow a union for mypy).
        if isinstance(component, Assignment):
            component.score = _pct(data.score)
            submitted = data.submitted
            if submitted:
                component.submitted_at = datetime.now(UTC)
        else:
            component.score = _pct(data.score)
            submitted = False
        await self.session.flush()

        return await self._verify_and_audit(
            component,
            action="education.record_grade",
            arguments={
                "kind": data.kind.value,
                "component_id": str(data.component_id),
                "score": str(data.score),
            },
            expected={"score": _pct(data.score)},
            changed={"score": _pct(data.score)},
            entity_type=data.kind.value,
            # ``submitted_at`` is checked for presence, not equality: the value is
            # generated here, and timestamp round-tripping differs by dialect.
            expect_set=("submitted_at",) if submitted else (),
        )

    # ---- Internals ----
    async def _verify_and_audit(
        self,
        entity: Any,
        *,
        action: str,
        arguments: dict[str, Any],
        expected: dict[str, Any],
        changed: dict[str, Any],
        entity_type: str,
        expect_set: tuple[str, ...] = (),
    ) -> Any:
        """Re-read the row from the DB, compare to intent, then audit (spec 15)."""
        await self.session.refresh(entity)
        actual = {field: _normalize(getattr(entity, field)) for field in expected}
        wanted = {field: _normalize(value) for field, value in expected.items()}
        unset = [field for field in expect_set if getattr(entity, field) is None]
        if actual != wanted or unset:
            await write_audit(
                self.session,
                action=action,
                source=self.source,
                entity_type=entity_type,
                entity_id=entity.id,
                arguments=arguments,
                result={
                    "error": "verification_failed",
                    "expected": {k: str(v) for k, v in wanted.items()},
                    "actual": {k: str(v) for k, v in actual.items()},
                    "unset": unset,
                },
                success=False,
            )
            raise EducationError(
                f"{entity_type} verification failed after write: "
                f"expected {wanted}, found {actual}"
                + (f", unset {unset}" if unset else "")
            )
        await write_audit(
            self.session,
            action=action,
            source=self.source,
            entity_type=entity_type,
            entity_id=entity.id,
            arguments=arguments,
            result={"entity_id": str(entity.id), "changed": changed},
        )
        return entity
