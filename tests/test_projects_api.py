"""HTTP-level tests for the Projects API."""

from __future__ import annotations

from datetime import date, timedelta

from httpx import AsyncClient


async def test_project_crud_over_http(client: AsyncClient) -> None:
    created = await client.post(
        "/api/v1/projects",
        json={"name": "Chiro", "priority": "high", "due_date": "2026-12-31"},
    )
    assert created.status_code == 201
    body = created.json()
    project_id = body["id"]
    assert body["status"] == "planning"
    assert body["progress"] == 0
    assert body["due_date"] == "2026-12-31"

    fetched = await client.get(f"/api/v1/projects/{project_id}")
    assert fetched.status_code == 200
    assert fetched.json()["name"] == "Chiro"

    patched = await client.patch(
        f"/api/v1/projects/{project_id}", json={"name": "Chiro v2", "progress": 25}
    )
    assert patched.status_code == 200
    assert patched.json()["name"] == "Chiro v2"
    assert patched.json()["progress"] == 25

    listed = await client.get("/api/v1/projects")
    assert listed.status_code == 200
    assert [p["name"] for p in listed.json()] == ["Chiro v2"]

    archived = await client.post(f"/api/v1/projects/{project_id}/archive")
    assert archived.status_code == 200
    assert archived.json()["status"] == "archived"
    assert (await client.get("/api/v1/projects")).json() == []


async def test_project_not_found_returns_404(client: AsyncClient) -> None:
    missing = "00000000-0000-0000-0000-000000000000"
    assert (await client.get(f"/api/v1/projects/{missing}")).status_code == 404
    assert (
        await client.patch(f"/api/v1/projects/{missing}", json={"name": "x"})
    ).status_code == 404


async def test_invalid_progress_rejected_by_validation(client: AsyncClient) -> None:
    created = await client.post("/api/v1/projects", json={"name": "Chiro"})
    project_id = created.json()["id"]

    assert (
        await client.patch(
            f"/api/v1/projects/{project_id}", json={"progress": 150}
        )
    ).status_code == 422


async def test_milestones_and_derived_progress(client: AsyncClient) -> None:
    project_id = (
        await client.post("/api/v1/projects", json={"name": "Chiro"})
    ).json()["id"]

    first = await client.post(
        f"/api/v1/projects/{project_id}/milestones", json={"name": "design"}
    )
    await client.post(
        f"/api/v1/projects/{project_id}/milestones", json={"name": "build"}
    )
    assert first.status_code == 201

    milestones = await client.get(f"/api/v1/projects/{project_id}/milestones")
    assert [m["name"] for m in milestones.json()] == ["design", "build"]

    # Derive progress from milestones (no 'progress' query parameter).
    derived = await client.post(f"/api/v1/projects/{project_id}/progress")
    assert derived.status_code == 200
    assert derived.json()["progress"] == 0


async def test_project_summary_endpoint(client: AsyncClient) -> None:
    today = date.today()
    await client.post(
        "/api/v1/projects",
        json={"name": "late", "due_date": (today - timedelta(days=1)).isoformat()},
    )
    await client.post("/api/v1/projects", json={"name": "open"})

    summary = await client.get("/api/v1/projects/summary")
    assert summary.status_code == 200
    body = summary.json()
    assert body["total_projects"] == 2
    assert body["by_status"]["planning"] == 2
    assert body["overdue_projects"] == 1


async def test_create_milestone_for_unknown_project_returns_404(
    client: AsyncClient,
) -> None:
    missing = "00000000-0000-0000-0000-000000000000"
    response = await client.post(
        f"/api/v1/projects/{missing}/milestones", json={"name": "design"}
    )
    assert response.status_code == 404
