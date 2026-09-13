"""Education API router (Phase 2).

Thin HTTP layer over ``EducationService`` (never repositories/SQL).

Spec reference: sections 6, 7.4, 17.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from infrastructure.database.session import get_session
from sqlalchemy.ext.asyncio import AsyncSession

from domains.education.schemas import (
    AssignmentCreate,
    AssignmentRead,
    CourseCreate,
    CourseProjection,
    CourseRead,
    CourseStanding,
    DeadlineRead,
    ExamCreate,
    ExamRead,
    GradeRecord,
    InstructorCreate,
    InstructorRead,
    UniversityCreate,
    UniversityRead,
)
from domains.education.service import EducationError, EducationService

router = APIRouter(prefix="/education", tags=["education"])


def get_service(session: AsyncSession = Depends(get_session)) -> EducationService:
    return EducationService(session, source="api")


def _http_error(exc: EducationError) -> HTTPException:
    code = (
        status.HTTP_404_NOT_FOUND
        if "not found" in str(exc)
        else status.HTTP_400_BAD_REQUEST
    )
    return HTTPException(code, str(exc))


@router.post(
    "/universities", response_model=UniversityRead, status_code=status.HTTP_201_CREATED
)
async def create_university(
    payload: UniversityCreate, service: EducationService = Depends(get_service)
) -> UniversityRead:
    return UniversityRead.model_validate(await service.create_university(payload))


@router.get("/universities", response_model=list[UniversityRead])
async def list_universities(
    service: EducationService = Depends(get_service),
) -> list[UniversityRead]:
    return [UniversityRead.model_validate(u) for u in await service.list_universities()]


@router.post(
    "/instructors", response_model=InstructorRead, status_code=status.HTTP_201_CREATED
)
async def create_instructor(
    payload: InstructorCreate, service: EducationService = Depends(get_service)
) -> InstructorRead:
    return InstructorRead.model_validate(await service.create_instructor(payload))


@router.get("/instructors", response_model=list[InstructorRead])
async def list_instructors(
    service: EducationService = Depends(get_service),
) -> list[InstructorRead]:
    return [InstructorRead.model_validate(i) for i in await service.list_instructors()]


@router.post("/courses", response_model=CourseRead, status_code=status.HTTP_201_CREATED)
async def create_course(
    payload: CourseCreate, service: EducationService = Depends(get_service)
) -> CourseRead:
    try:
        course = await service.create_course(payload)
    except EducationError as exc:
        raise _http_error(exc) from exc
    return CourseRead.model_validate(course)


@router.get("/courses", response_model=list[CourseRead])
async def list_courses(
    term: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    service: EducationService = Depends(get_service),
) -> list[CourseRead]:
    courses = await service.list_courses(term=term, limit=limit, offset=offset)
    return [CourseRead.model_validate(c) for c in courses]


@router.get("/courses/{course_id}", response_model=CourseRead)
async def get_course(
    course_id: uuid.UUID, service: EducationService = Depends(get_service)
) -> CourseRead:
    try:
        course = await service.get_course(course_id)
    except EducationError as exc:
        raise _http_error(exc) from exc
    return CourseRead.model_validate(course)


@router.get("/courses/{course_id}/standing", response_model=CourseStanding)
async def get_standing(
    course_id: uuid.UUID, service: EducationService = Depends(get_service)
) -> CourseStanding:
    try:
        return await service.get_course_standing(course_id)
    except EducationError as exc:
        raise _http_error(exc) from exc


@router.get("/courses/{course_id}/projection", response_model=CourseProjection)
async def get_projection(
    course_id: uuid.UUID,
    target_percent: Decimal = Query(default=Decimal("85"), ge=0, le=100),
    service: EducationService = Depends(get_service),
) -> CourseProjection:
    try:
        return await service.calculate_grade_projection(
            course_id, target_percent=target_percent
        )
    except EducationError as exc:
        raise _http_error(exc) from exc


@router.post(
    "/assignments", response_model=AssignmentRead, status_code=status.HTTP_201_CREATED
)
async def create_assignment(
    payload: AssignmentCreate, service: EducationService = Depends(get_service)
) -> AssignmentRead:
    try:
        assignment = await service.create_assignment(payload)
    except EducationError as exc:
        raise _http_error(exc) from exc
    return AssignmentRead.model_validate(assignment)


@router.get("/assignments", response_model=list[AssignmentRead])
async def list_assignments(
    course_id: uuid.UUID = Query(...),
    service: EducationService = Depends(get_service),
) -> list[AssignmentRead]:
    try:
        assignments = await service.list_assignments(course_id)
    except EducationError as exc:
        raise _http_error(exc) from exc
    return [AssignmentRead.model_validate(a) for a in assignments]


@router.post("/exams", response_model=ExamRead, status_code=status.HTTP_201_CREATED)
async def create_exam(
    payload: ExamCreate, service: EducationService = Depends(get_service)
) -> ExamRead:
    try:
        exam = await service.create_exam(payload)
    except EducationError as exc:
        raise _http_error(exc) from exc
    return ExamRead.model_validate(exam)


@router.get("/exams", response_model=list[ExamRead])
async def list_exams(
    course_id: uuid.UUID = Query(...),
    service: EducationService = Depends(get_service),
) -> list[ExamRead]:
    try:
        exams = await service.list_exams(course_id)
    except EducationError as exc:
        raise _http_error(exc) from exc
    return [ExamRead.model_validate(e) for e in exams]


@router.post("/grades")
async def record_grade(
    payload: GradeRecord, service: EducationService = Depends(get_service)
) -> dict[str, object]:
    try:
        component = await service.record_grade(payload)
    except EducationError as exc:
        raise _http_error(exc) from exc
    return {
        "success": True,
        "kind": payload.kind.value,
        "component_id": str(component.id),
        "title": component.title,
        "score": str(component.score),
        "max_score": str(component.max_score),
    }


@router.get("/deadlines", response_model=list[DeadlineRead])
async def list_deadlines(
    days: int = Query(default=7, ge=0, le=365),
    service: EducationService = Depends(get_service),
) -> list[DeadlineRead]:
    return await service.get_upcoming_academic_deadlines(days=days)
