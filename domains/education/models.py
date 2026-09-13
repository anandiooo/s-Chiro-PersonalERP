"""Education ORM models (Phase 2).

Models the academic side of life: universities, instructors, courses, and the
graded components (assignments and exams) that determine a course result.

Assignments and exams are separate tables because they have genuinely different
dates and semantics, but they share a graded shape (``weight_percent``,
``max_score``, optional ``score``) so grade projection can treat them uniformly.

Scores are ``Numeric``/``Decimal`` -- never float.

Spec reference: sections 7.4, 18.
"""

from __future__ import annotations

import enum
import uuid
from datetime import date, datetime
from decimal import Decimal

from core.db_base import BaseModel
from sqlalchemy import (
    JSON,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import Uuid

# JSONB on PostgreSQL, generic JSON elsewhere (e.g. SQLite in tests).
JSONType = JSON().with_variant(JSONB(), "postgresql")


class GradeComponentKind(enum.StrEnum):
    """Which table a graded component lives in."""

    ASSIGNMENT = "assignment"
    EXAM = "exam"


class University(BaseModel):
    """A university or school."""

    __tablename__ = "universities"

    name: Mapped[str] = mapped_column(String(160), nullable=False)
    country: Mapped[str | None] = mapped_column(String(80), nullable=True)

    __table_args__ = (Index("ix_universities_name", "name"),)


class Instructor(BaseModel):
    """A lecturer or teacher."""

    __tablename__ = "instructors"

    name: Mapped[str] = mapped_column(String(160), nullable=False)
    email: Mapped[str | None] = mapped_column(String(160), nullable=True)
    university_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("universities.id", ondelete="SET NULL"),
        nullable=True,
    )

    __table_args__ = (Index("ix_instructors_university_id", "university_id"),)


class Course(BaseModel):
    """A course taken in a given term."""

    __tablename__ = "courses"

    code: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    term: Mapped[str | None] = mapped_column(String(40), nullable=True)
    credits: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    score_scale_max: Mapped[Decimal] = mapped_column(
        Numeric(6, 2), nullable=False, default=Decimal("100")
    )

    university_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("universities.id", ondelete="SET NULL"),
        nullable=True,
    )
    instructor_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("instructors.id", ondelete="SET NULL"),
        nullable=True,
    )

    extra_data: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)

    assignments: Mapped[list[Assignment]] = relationship(
        back_populates="course", cascade="all, delete-orphan"
    )
    exams: Mapped[list[Exam]] = relationship(
        back_populates="course", cascade="all, delete-orphan"
    )

    __table_args__ = (
        CheckConstraint("credits > 0", name="ck_courses_credits_positive"),
        CheckConstraint("score_scale_max > 0", name="ck_courses_score_scale_positive"),
        Index("ix_courses_code", "code"),
        Index("ix_courses_term", "term"),
        Index("ix_courses_university_id", "university_id"),
    )


class Assignment(BaseModel):
    """A graded assignment inside a course."""

    __tablename__ = "assignments"

    course_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("courses.id", ondelete="CASCADE"),
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    weight_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    max_score: Mapped[Decimal] = mapped_column(
        Numeric(6, 2), nullable=False, default=Decimal("100")
    )
    # NULL score means "not graded yet".
    score: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    course: Mapped[Course] = relationship(back_populates="assignments")

    __table_args__ = (
        CheckConstraint(
            "weight_percent >= 0 AND weight_percent <= 100",
            name="ck_assignments_weight_range",
        ),
        CheckConstraint("max_score > 0", name="ck_assignments_max_score_positive"),
        CheckConstraint(
            "score IS NULL OR score >= 0", name="ck_assignments_score_non_negative"
        ),
        Index("ix_assignments_course_id", "course_id"),
        Index("ix_assignments_due_date", "due_date"),
    )


class Exam(BaseModel):
    """A graded exam inside a course."""

    __tablename__ = "exams"

    course_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("courses.id", ondelete="CASCADE"),
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    exam_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    weight_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    max_score: Mapped[Decimal] = mapped_column(
        Numeric(6, 2), nullable=False, default=Decimal("100")
    )
    # NULL score means "not graded yet".
    score: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)

    course: Mapped[Course] = relationship(back_populates="exams")

    __table_args__ = (
        CheckConstraint(
            "weight_percent >= 0 AND weight_percent <= 100", name="ck_exams_weight_range"
        ),
        CheckConstraint("max_score > 0", name="ck_exams_max_score_positive"),
        CheckConstraint("score IS NULL OR score >= 0", name="ck_exams_score_non_negative"),
        Index("ix_exams_course_id", "course_id"),
        Index("ix_exams_exam_date", "exam_date"),
    )
