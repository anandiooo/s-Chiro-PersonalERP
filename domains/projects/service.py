"""Project service -- business logic (Phase 1).

Follows the finance reference slice: all rules live here, every state-changing
action is audited (spec 14), and every write is VERIFIED by re-reading the row
from the database and comparing it against what was intended before success is
reported (spec 15). Progress can be derived deterministically from milestones --
never by the LLM (spec RULES 5).

The service operates inside the caller's session/transaction.

Spec reference: sections 7.2, 9, 14, 15.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Any

from core.audit import write_audit
from sqlalchemy.ext.asyncio import AsyncSession

from domains.projects.models import Milestone, Project, ProjectStatus
from domains.projects.repository import MilestoneRepository, ProjectRepository
from domains.projects.schemas import (
    MilestoneCreate,
    ProjectCreate,
    ProjectSummary,
    ProjectUpdate,
)

_PROJECT_FIELDS = (
    "name",
    "description",
    "status",
    "priority",
    "progress",
    "start_date",
    "due_date",
)


def _norm(value: Any) -> Any:
    """Normalize a value for comparison (enums -> their stored value)."""
    return value.value if hasattr(value, "value") else value


class ProjectError(Exception):
    """Domain error for invalid project operations."""


class ProjectService:
    """Coordinates project repositories, audit and verification."""

    def __init__(self, session: AsyncSession, *, source: str = "api") -> None:
        self.session = session
        self.source = source
        self.projects = ProjectRepository(session)
        self.milestones = MilestoneRepository(session)

    # ---- Reads ----
    async def get_project(self, project_id: uuid.UUID) -> Project:
        project = await self.projects.get(project_id)
        if project is None:
            raise ProjectError(f"project not found: {project_id}")
        return project

    async def list_projects(
        self,
        *,
        status: ProjectStatus | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Project]:
        return await self.projects.list_filtered(
            status=status, limit=limit, offset=offset
        )

    async def list_milestones(self, project_id: uuid.UUID) -> list[Milestone]:
        await self.get_project(project_id)
        return await self.milestones.list_by_project(project_id)

    async def get_summary(self, *, today: date | None = None) -> ProjectSummary:
        """Deterministic roll-up computed in SQL (spec 9)."""
        today = today or date.today()
        by_status = await self.projects.count_by_status()
        overdue = await self.projects.count_overdue(today=today)
        return ProjectSummary(
            total_projects=sum(by_status.values()),
            by_status=by_status,
            overdue_projects=overdue,
        )

    # ---- Writes ----
    async def create_project(self, data: ProjectCreate) -> Project:
        project = Project(
            name=data.name,
            description=data.description,
            status=ProjectStatus.PLANNING,
            priority=data.priority,
            progress=0,
            start_date=data.start_date,
            due_date=data.due_date,
            extra_data={},
        )
        await self.projects.add(project)
        return await self._verify_and_audit(
            project,
            action="projects.create_project",
            arguments=data.model_dump(mode="json"),
            expected={
                "name": data.name,
                "status": ProjectStatus.PLANNING,
                "priority": data.priority,
                "progress": 0,
                "due_date": data.due_date,
            },
            changed={"name": data.name, "priority": _norm(data.priority)},
        )

    async def update_project(
        self, project_id: uuid.UUID, data: ProjectUpdate
    ) -> Project:
        """Apply a partial update.

        Note: a field explicitly set to ``None`` means "not supplied" (Pydantic
        cannot distinguish the two here), so updates cannot clear nullable
        fields -- use a dedicated endpoint if that becomes necessary.
        """
        project = await self.get_project(project_id)
        changed = self._apply_update(project, data)
        if not changed:
            raise ProjectError("no updatable fields supplied")
        await self.session.flush()
        return await self._verify_and_audit(
            project,
            action="projects.update_project",
            arguments={"project_id": str(project_id), **data.model_dump(mode="json")},
            expected={field: getattr(project, field) for field in changed},
            changed=changed,
        )

    async def archive_project(self, project_id: uuid.UUID) -> Project:
        project = await self.get_project(project_id)
        if project.status is ProjectStatus.ARCHIVED:
            raise ProjectError("project is already archived")
        project.status = ProjectStatus.ARCHIVED
        await self.session.flush()
        return await self._verify_and_audit(
            project,
            action="projects.archive_project",
            arguments={"project_id": str(project_id)},
            expected={"status": ProjectStatus.ARCHIVED},
            changed={"status": ProjectStatus.ARCHIVED.value},
        )

    async def create_milestone(
        self, project_id: uuid.UUID, data: MilestoneCreate
    ) -> Milestone:
        await self.get_project(project_id)
        milestone = Milestone(
            project_id=project_id,
            name=data.name,
            due_date=data.due_date,
            position=data.position,
            completed_at=None,
        )
        await self.milestones.add(milestone)
        await self.session.refresh(milestone)
        if milestone.name != data.name:
            await write_audit(
                self.session,
                action="projects.create_milestone",
                source=self.source,
                entity_type="milestone",
                entity_id=milestone.id,
                arguments={"project_id": str(project_id), **data.model_dump(mode="json")},
                result={"error": "verification_failed"},
                success=False,
            )
            raise ProjectError("milestone verification failed after write")
        await self._recompute_progress(project_id)
        await write_audit(
            self.session,
            action="projects.create_milestone",
            source=self.source,
            entity_type="milestone",
            entity_id=milestone.id,
            arguments={"project_id": str(project_id), **data.model_dump(mode="json")},
            result={"milestone_id": str(milestone.id), "name": milestone.name},
        )
        return milestone

    async def complete_milestone(self, milestone_id: uuid.UUID) -> Milestone:
        milestone = await self.milestones.get(milestone_id)
        if milestone is None:
            raise ProjectError(f"milestone not found: {milestone_id}")
        if milestone.completed_at is not None:
            raise ProjectError("milestone is already completed")
        project_id = milestone.project_id
        milestone.completed_at = datetime.now(UTC)
        await self.session.flush()
        await self.session.refresh(milestone)
        if milestone.completed_at is None:
            await write_audit(
                self.session,
                action="projects.complete_milestone",
                source=self.source,
                entity_type="milestone",
                entity_id=milestone.id,
                arguments={"milestone_id": str(milestone_id)},
                result={"error": "verification_failed"},
                success=False,
            )
            raise ProjectError("milestone verification failed after write")
        await self._recompute_progress(project_id)
        await write_audit(
            self.session,
            action="projects.complete_milestone",
            source=self.source,
            entity_type="milestone",
            entity_id=milestone.id,
            arguments={"milestone_id": str(milestone_id)},
            result={
                "milestone_id": str(milestone.id),
                "completed_at": milestone.completed_at.isoformat(),
            },
        )
        return milestone

    async def update_project_progress(
        self, project_id: uuid.UUID, *, progress: int | None = None
    ) -> Project:
        """Set progress explicitly, or derive it from milestone completion.

        ``progress=None`` means "derive it deterministically from how many
        milestones are complete" (spec RULE 5).
        """
        project = await self.get_project(project_id)
        if progress is None:
            total, completed = await self.milestones.completion_counts(project_id)
            if total == 0:
                raise ProjectError("cannot derive progress: project has no milestones")
            progress = round(completed / total * 100)
        if not 0 <= progress <= 100:
            raise ProjectError("progress must be between 0 and 100")

        self._apply_progress(project, progress)
        await self.session.flush()
        return await self._verify_and_audit(
            project,
            action="projects.update_progress",
            arguments={"project_id": str(project_id), "progress": progress},
            expected={"progress": progress, "status": project.status},
            changed={"progress": progress, "status": project.status.value},
        )

    # ---- Internals ----
    def _apply_update(self, project: Project, data: ProjectUpdate) -> dict[str, object]:
        """Apply supplied fields, returning a compact change summary."""
        changed: dict[str, object] = {}
        for field in _PROJECT_FIELDS:
            value = getattr(data, field)
            if value is None or getattr(project, field) == value:
                continue
            setattr(project, field, value)
            changed[field] = _norm(value)
        return changed

    @staticmethod
    def _apply_progress(project: Project, progress: int) -> None:
        """Set progress and keep the status consistent with it.

        One rule, used both by an explicit progress update and by the derived
        progress that milestone completion recalculates -- reaching 100% should
        complete the project however the number was arrived at.
        """
        project.progress = progress
        if progress == 100:
            project.status = ProjectStatus.COMPLETED
        elif project.status is ProjectStatus.COMPLETED:
            # Progress moved back below 100 -> the project is active again.
            project.status = ProjectStatus.ACTIVE

    async def _recompute_progress(self, project_id: uuid.UUID) -> None:
        """Derive project progress from milestone completion (deterministic)."""
        project = await self.projects.get(project_id)
        if project is None:
            return
        total, completed = await self.milestones.completion_counts(project_id)
        if total == 0:
            return
        self._apply_progress(project, round(completed / total * 100))
        await self.session.flush()

    async def _verify_and_audit(
        self,
        project: Project,
        *,
        action: str,
        arguments: dict[str, Any],
        expected: dict[str, Any],
        changed: dict[str, Any],
    ) -> Project:
        """Re-read the row from the DB, compare to intent, then audit.

        A mismatch or a vanished row means the write did not land as intended:
        the action is audited as a failure and an error is raised, so the caller
        never reports false success (spec 15).
        """
        await self.session.refresh(project)
        actual = {field: _norm(getattr(project, field)) for field in expected}
        wanted = {field: _norm(value) for field, value in expected.items()}
        if actual != wanted:
            await write_audit(
                self.session,
                action=action,
                source=self.source,
                entity_type="project",
                entity_id=project.id,
                arguments=arguments,
                result={
                    "error": "verification_failed",
                    "expected": {k: str(v) for k, v in wanted.items()},
                    "actual": {k: str(v) for k, v in actual.items()},
                },
                success=False,
            )
            raise ProjectError(
                f"project verification failed after write: "
                f"expected {wanted}, found {actual}"
            )
        await write_audit(
            self.session,
            action=action,
            source=self.source,
            entity_type="project",
            entity_id=project.id,
            arguments=arguments,
            result={
                "project_id": str(project.id),
                "changed": changed,
                "status": project.status.value,
            },
        )
        return project
