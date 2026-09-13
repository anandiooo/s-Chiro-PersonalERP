"""HTTP-level tests for the Tasks API."""

from __future__ import annotations

from datetime import date, timedelta

from httpx import AsyncClient


async def test_task_crud_over_http(client: AsyncClient) -> None:
    due = (date.today() + timedelta(days=2)).isoformat()
    created = await client.post(
        "/api/v1/tasks",
        json={"title": "Submit OS assignment", "due_date": due, "priority": "high"},
    )
    assert created.status_code == 201
    task_id = created.json()["id"]
    assert created.json()["status"] == "todo"

    patched = await client.patch(
        f"/api/v1/tasks/{task_id}", json={"title": "Submit OS assignment v2"}
    )
    assert patched.status_code == 200
    assert patched.json()["title"] == "Submit OS assignment v2"

    completed = await client.post(f"/api/v1/tasks/{task_id}/complete")
    assert completed.status_code == 200
    assert completed.json()["status"] == "done"
    assert completed.json()["completed_at"] is not None

    # A completed task is no longer returned by the open-only default listing.
    assert (await client.get("/api/v1/tasks")).json() == []
    listed = await client.get("/api/v1/tasks", params={"status": "done"})
    assert [t["id"] for t in listed.json()] == [task_id]

    deleted = await client.delete(f"/api/v1/tasks/{task_id}")
    assert deleted.status_code == 204
    assert (await client.get(f"/api/v1/tasks/{task_id}")).status_code == 404


async def test_task_not_found_and_invalid_input(client: AsyncClient) -> None:
    missing = "00000000-0000-0000-0000-000000000000"
    assert (await client.get(f"/api/v1/tasks/{missing}")).status_code == 404
    assert (await client.post("/api/v1/tasks", json={"title": ""})).status_code == 422
    assert (
        await client.post("/api/v1/tasks", json={"title": "x", "estimated_minutes": 0})
    ).status_code == 422


async def test_overdue_and_upcoming_endpoints(client: AsyncClient) -> None:
    today = date.today()
    await client.post(
        "/api/v1/tasks",
        json={"title": "late", "due_date": (today - timedelta(days=3)).isoformat()},
    )
    await client.post(
        "/api/v1/tasks",
        json={"title": "soon", "due_date": (today + timedelta(days=2)).isoformat()},
    )
    await client.post(
        "/api/v1/tasks",
        json={"title": "far", "due_date": (today + timedelta(days=90)).isoformat()},
    )

    overdue = await client.get("/api/v1/tasks/overdue")
    upcoming = await client.get("/api/v1/tasks/upcoming", params={"days": 7})

    assert [t["title"] for t in overdue.json()] == ["late"]
    assert [t["title"] for t in upcoming.json()] == ["soon"]


async def test_dependencies_and_blockers_over_http(client: AsyncClient) -> None:
    prerequisite = (await client.post("/api/v1/tasks", json={"title": "design"})).json()
    dependent = (await client.post("/api/v1/tasks", json={"title": "build"})).json()

    linked = await client.post(
        f"/api/v1/tasks/{dependent['id']}/dependencies",
        params={"depends_on_id": prerequisite["id"]},
    )
    assert linked.status_code == 201

    blockers = await client.get(f"/api/v1/tasks/{dependent['id']}/blockers")
    assert [t["id"] for t in blockers.json()] == [prerequisite["id"]]

    # Completing a blocked task is refused...
    blocked = await client.post(f"/api/v1/tasks/{dependent['id']}/complete")
    assert blocked.status_code == 400
    assert "blocked by" in blocked.json()["detail"]

    # ...until the prerequisite is done.
    await client.post(f"/api/v1/tasks/{prerequisite['id']}/complete")
    assert (
        await client.post(f"/api/v1/tasks/{dependent['id']}/complete")
    ).status_code == 200


async def test_cycle_and_self_dependency_rejected(client: AsyncClient) -> None:
    first = (await client.post("/api/v1/tasks", json={"title": "a"})).json()
    second = (await client.post("/api/v1/tasks", json={"title": "b"})).json()

    self_link = await client.post(
        f"/api/v1/tasks/{first['id']}/dependencies",
        params={"depends_on_id": first["id"]},
    )
    assert self_link.status_code == 400

    await client.post(
        f"/api/v1/tasks/{second['id']}/dependencies",
        params={"depends_on_id": first["id"]},
    )
    cycle = await client.post(
        f"/api/v1/tasks/{first['id']}/dependencies",
        params={"depends_on_id": second["id"]},
    )
    assert cycle.status_code == 400
    assert "cycle" in cycle.json()["detail"]


async def test_task_linked_to_project_and_filtered(client: AsyncClient) -> None:
    project_id = (
        await client.post("/api/v1/projects", json={"name": "Chiro"})
    ).json()["id"]

    await client.post(
        "/api/v1/tasks", json={"title": "wire agent", "project_id": project_id}
    )
    await client.post("/api/v1/tasks", json={"title": "unrelated"})

    filtered = await client.get("/api/v1/tasks", params={"project_id": project_id})
    assert [t["title"] for t in filtered.json()] == ["wire agent"]


async def test_task_summary_endpoint(client: AsyncClient) -> None:
    today = date.today()
    await client.post(
        "/api/v1/tasks",
        json={"title": "late", "due_date": (today - timedelta(days=1)).isoformat()},
    )
    await client.post(
        "/api/v1/tasks", json={"title": "today", "due_date": today.isoformat()}
    )

    summary = await client.get("/api/v1/tasks/summary")
    assert summary.status_code == 200
    body = summary.json()
    assert body["overdue"] == 1
    assert body["due_today"] == 1
    assert body["total_open"] == 2
