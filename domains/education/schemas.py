"""Education Pydantic schemas (Phase 2).

Spec reference: sections 7.4, 17.
"""

from __future__ import annotations

import uuid
from datetime import date as date_type
from datetime import datetime
from decimal import Decimal

from core.schemas import BaseSchema
from pydantic import Field

from domains.education.models import GradeComponentKind

MAX_WEIGHT = Decimal("100")


class UniversityCreate(BaseSchema):
    name: str = Field(min_length=1, max_length=160)
    country: str | None = Field(default=None, max_length=80)


class UniversityRead(BaseSchema):
    id: uuid.UUID
    name: str
    country: str | None


class InstructorCreate(BaseSchema):
    name: str = Field(min_length=1, max_length=160)
    email: str | None = Field(default=None, max_length=160)
    university_id: uuid.UUID | None = None


class InstructorRead(BaseSchema):
    id: uuid.UUID
    name: str
    email: str | None
    university_id: uuid.UUID | None


class CourseCreate(BaseSchema):
    code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=160)
    term: str | None = Field(default=None, max_length=40)
    credits: int = Field(default=3, gt=0, le=60)
    university_id: uuid.UUID | None = None
    instructor_id: uuid.UUID | None = None


class CourseRead(BaseSchema):
    id: uuid.UUID
    code: str
    name: str
    term: str | None
    credits: int
    university_id: uuid.UUID | None
    instructor_id: uuid.UUID | None


class AssignmentCreate(BaseSchema):
    course_id: uuid.UUID
    title: str = Field(min_length=1, max_length=200)
    description: str | None = None
    due_date: date_type | None = None
    weight_percent: Decimal = Field(gt=0, le=MAX_WEIGHT, max_digits=5, decimal_places=2)
    max_score: Decimal = Field(default=Decimal("100"), gt=0, max_digits=6, decimal_places=2)


class AssignmentRead(BaseSchema):
    id: uuid.UUID
    course_id: uuid.UUID
    title: str
    description: str | None
    due_date: date_type | None
    weight_percent: Decimal
    max_score: Decimal
    score: Decimal | None
    submitted_at: datetime | None


class ExamCreate(BaseSchema):
    course_id: uuid.UUID
    title: str = Field(min_length=1, max_length=200)
    exam_date: date_type | None = None
    weight_percent: Decimal = Field(gt=0, le=MAX_WEIGHT, max_digits=5, decimal_places=2)
    max_score: Decimal = Field(default=Decimal("100"), gt=0, max_digits=6, decimal_places=2)


class ExamRead(BaseSchema):
    id: uuid.UUID
    course_id: uuid.UUID
    title: str
    exam_date: date_type | None
    weight_percent: Decimal
    max_score: Decimal
    score: Decimal | None


class GradeRecord(BaseSchema):
    """Record a score for one assignment or exam."""

    kind: GradeComponentKind
    component_id: uuid.UUID
    score: Decimal = Field(ge=0, max_digits=6, decimal_places=2)
    submitted: bool = False


class DeadlineRead(BaseSchema):
    """One upcoming academic deadline (assignment or exam)."""

    kind: GradeComponentKind
    component_id: uuid.UUID
    course_id: uuid.UUID
    course_code: str
    title: str
    due_date: date_type
    weight_percent: Decimal


class CourseProjection(BaseSchema):
    """Deterministic "what do I need on the final?" answer."""

    course_id: uuid.UUID
    course_code: str
    target_percent: Decimal
    current_percent: Decimal
    remaining_weight_percent: Decimal
    graded_weight_percent: Decimal
    required_remaining_percent: Decimal | None
    achievable: bool
    already_achieved: bool


class CourseStanding(BaseSchema):
    """Compact view of where a course currently stands."""

    course_id: uuid.UUID
    course_code: str
    course_name: str
    credits: int
    current_percent: Decimal
    band: str
    graded_components: int
    total_components: int
