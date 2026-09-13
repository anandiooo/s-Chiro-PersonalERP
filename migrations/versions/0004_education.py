"""create education tables (universities, instructors, courses, assignments, exams)

Revision ID: 0004_education
Revises: 0003_projects_tasks
Create Date: 2026-09-13

Hand-written to match domains/education/models.py. Scores and weights are
NUMERIC (never float). ``score IS NULL`` means "not graded yet".
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0004_education"
down_revision: str | None = "0003_projects_tasks"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _timestamps() -> tuple[sa.Column, ...]:
    """Fresh ``created_at``/``updated_at`` columns for each table.

    Column objects are stateful, so they cannot be shared between
    ``op.create_table`` calls.
    """
    return (
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )


def _grade_component_columns() -> tuple[sa.Column, ...]:
    """Columns shared by ``assignments`` and ``exams`` (fresh per table)."""
    return (
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("weight_percent", sa.Numeric(precision=5, scale=2), nullable=False),
        sa.Column("max_score", sa.Numeric(precision=6, scale=2), nullable=False),
        sa.Column("score", sa.Numeric(precision=6, scale=2), nullable=True),
    )


def upgrade() -> None:
    op.create_table(
        "universities",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("country", sa.String(length=80), nullable=True),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_universities_name", "universities", ["name"])

    op.create_table(
        "instructors",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("email", sa.String(length=160), nullable=True),
        sa.Column("university_id", sa.Uuid(), nullable=True),
        *_timestamps(),
        sa.ForeignKeyConstraint(["university_id"], ["universities.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_instructors_university_id", "instructors", ["university_id"])

    op.create_table(
        "courses",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=40), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("term", sa.String(length=40), nullable=True),
        sa.Column("credits", sa.Integer(), nullable=False),
        sa.Column("score_scale_max", sa.Numeric(precision=6, scale=2), nullable=False),
        sa.Column("university_id", sa.Uuid(), nullable=True),
        sa.Column("instructor_id", sa.Uuid(), nullable=True),
        sa.Column("extra_data", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        *_timestamps(),
        sa.CheckConstraint("credits > 0", name="ck_courses_credits_positive"),
        sa.CheckConstraint("score_scale_max > 0", name="ck_courses_score_scale_positive"),
        sa.ForeignKeyConstraint(["university_id"], ["universities.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["instructor_id"], ["instructors.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_courses_code", "courses", ["code"])
    op.create_index("ix_courses_term", "courses", ["term"])
    op.create_index("ix_courses_university_id", "courses", ["university_id"])

    op.create_table(
        "assignments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("course_id", sa.Uuid(), nullable=False),
        *_grade_component_columns(),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            "weight_percent >= 0 AND weight_percent <= 100",
            name="ck_assignments_weight_range",
        ),
        sa.CheckConstraint("max_score > 0", name="ck_assignments_max_score_positive"),
        sa.CheckConstraint(
            "score IS NULL OR score >= 0", name="ck_assignments_score_non_negative"
        ),
        sa.ForeignKeyConstraint(["course_id"], ["courses.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_assignments_course_id", "assignments", ["course_id"])
    op.create_index("ix_assignments_due_date", "assignments", ["due_date"])

    op.create_table(
        "exams",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("course_id", sa.Uuid(), nullable=False),
        *_grade_component_columns(),
        sa.Column("exam_date", sa.Date(), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            "weight_percent >= 0 AND weight_percent <= 100", name="ck_exams_weight_range"
        ),
        sa.CheckConstraint("max_score > 0", name="ck_exams_max_score_positive"),
        sa.CheckConstraint("score IS NULL OR score >= 0", name="ck_exams_score_non_negative"),
        sa.ForeignKeyConstraint(["course_id"], ["courses.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_exams_course_id", "exams", ["course_id"])
    op.create_index("ix_exams_exam_date", "exams", ["exam_date"])


def downgrade() -> None:
    op.drop_index("ix_exams_exam_date", table_name="exams")
    op.drop_index("ix_exams_course_id", table_name="exams")
    op.drop_table("exams")

    op.drop_index("ix_assignments_due_date", table_name="assignments")
    op.drop_index("ix_assignments_course_id", table_name="assignments")
    op.drop_table("assignments")

    op.drop_index("ix_courses_university_id", table_name="courses")
    op.drop_index("ix_courses_term", table_name="courses")
    op.drop_index("ix_courses_code", table_name="courses")
    op.drop_table("courses")

    op.drop_index("ix_instructors_university_id", table_name="instructors")
    op.drop_table("instructors")

    op.drop_index("ix_universities_name", table_name="universities")
    op.drop_table("universities")
