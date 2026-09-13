"""Tests for the Phase 7 integrations: GitHub, Notion, Google Calendar.

No test here touches the network. Each client takes an injectable transport, so
the suite records the exact request that would have gone out -- which is the only
way to assert on things that are invisible at runtime: the shape of the payload,
whether the credential is in the header, and whether the OAuth2 token was reused
rather than re-fetched on every call.
"""

from __future__ import annotations

import json
import uuid
from datetime import date, timedelta
from decimal import Decimal

import httpx
import pytest
from apps.api.main import app
from core.config import Settings, get_settings
from domains.tasks.schemas import TaskCreate
from domains.tasks.service import TaskService
from httpx import AsyncClient
from infrastructure.calendar.adapter import CalendarAdapter
from infrastructure.calendar.client import CalendarClient, CalendarError, all_day_span
from infrastructure.github.adapter import GitHubAdapter, issue_body_for_task
from infrastructure.github.client import GitHubClient, GitHubError
from infrastructure.github.router import get_github_client
from infrastructure.notion.adapter import NotionAdapter
from infrastructure.notion.client import NotionClient, NotionError, PageRef
from sqlalchemy.ext.asyncio import AsyncSession

TOKEN = "ghp_supersecretvalue"


class Recorder:
    """An httpx transport that answers from a table and records every request."""

    def __init__(self, responses: dict[str, httpx.Response] | None = None) -> None:
        self.requests: list[httpx.Request] = []
        self.bodies: list[str] = []
        self.responses = responses or {}
        self.default = httpx.Response(200, json={})

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        self.bodies.append(request.content.decode() if request.content else "")
        for fragment, response in self.responses.items():
            if fragment in str(request.url):
                return response
        return self.default

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)

    def json_body(self, index: int) -> dict:
        return json.loads(self.bodies[index])

    @property
    def urls(self) -> list[str]:
        return [str(request.url) for request in self.requests]


def _issue(number: int = 42, title: str = "Fix the thing") -> dict:
    return {
        "number": number,
        "title": title,
        "html_url": f"https://github.com/o/r/issues/{number}",
        "state": "open",
    }


# --------------------------------------------------------------------------
# GitHub
# --------------------------------------------------------------------------
def test_github_client_refuses_to_be_constructed_without_credentials() -> None:
    with pytest.raises(GitHubError):
        GitHubClient("", "owner/name")
    with pytest.raises(GitHubError):
        GitHubClient(TOKEN, "not-a-repository")


def test_github_client_never_renders_its_token() -> None:
    """A token in a traceback is a token in a log file (spec 25)."""
    assert TOKEN not in repr(GitHubClient(TOKEN, "owner/name"))


async def test_create_issue_posts_the_expected_payload() -> None:
    recorder = Recorder({"/issues": httpx.Response(201, json=_issue())})
    client = GitHubClient(TOKEN, "owner/name", transport=recorder.transport)

    issue = await client.create_issue(title="Fix the thing", body="Details")

    assert issue.number == 42
    assert issue.state == "open"
    request = recorder.requests[0]
    assert str(request.url) == "https://api.github.com/repos/owner/name/issues"
    assert request.headers["Authorization"] == f"Bearer {TOKEN}"
    assert recorder.json_body(0) == {"title": "Fix the thing", "body": "Details"}


async def test_no_labels_are_sent_by_default() -> None:
    """Inventing labels would 422 on a repository that has never seen them."""
    recorder = Recorder({"/issues": httpx.Response(201, json=_issue())})
    client = GitHubClient(TOKEN, "owner/name", transport=recorder.transport)

    await client.create_issue(title="Fix the thing")

    assert "labels" not in recorder.json_body(0)


async def test_rejected_request_becomes_a_typed_error_without_the_token() -> None:
    recorder = Recorder(
        {"/issues": httpx.Response(422, text='{"message":"Validation Failed"}')}
    )
    client = GitHubClient(TOKEN, "owner/name", transport=recorder.transport)

    with pytest.raises(GitHubError) as caught:
        await client.create_issue(title="nope")

    assert "422" in str(caught.value)
    assert TOKEN not in str(caught.value)


async def test_list_open_issues_ignores_pull_requests() -> None:
    """The issues endpoint also returns PRs; reporting one as an issue is a lie."""
    recorder = Recorder(
        {
            "/issues": httpx.Response(
                200,
                json=[_issue(1, "Real issue"), {**_issue(2, "A PR"), "pull_request": {}}],
            )
        }
    )
    client = GitHubClient(TOKEN, "owner/name", transport=recorder.transport)

    issues = await client.list_open_issues()

    assert [issue.number for issue in issues] == [1]


async def test_issue_body_traces_back_to_the_task(db_session: AsyncSession) -> None:
    task = await TaskService(db_session).create_task(
        TaskCreate(title="Submit report", due_date=date(2026, 9, 20))
    )

    body = issue_body_for_task(task)

    assert str(task.id) in body
    assert "2026-09-20" in body
    assert "Submit report" not in body  # the title is the issue title, not the body


async def test_github_router_is_hidden_until_enabled(client: AsyncClient) -> None:
    response = await client.get("/api/v1/integrations/github/issues")
    assert response.status_code == 404


async def test_github_router_reports_missing_credentials(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    settings = get_settings()
    original_enabled, original_token = settings.github_enabled, settings.github_token
    settings.github_enabled, settings.github_token = True, ""
    try:
        response = await client.get("/api/v1/integrations/github/issues")
        assert response.status_code == 503
    finally:
        settings.github_enabled, settings.github_token = original_enabled, original_token


async def test_github_router_opens_an_issue_for_a_task(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    task = await TaskService(db_session).create_task(TaskCreate(title="Ship it"))
    recorder = Recorder({"/issues": httpx.Response(201, json=_issue(7, "Ship it"))})
    fake = GitHubClient(TOKEN, "owner/name", transport=recorder.transport)
    app.dependency_overrides[get_github_client] = lambda: fake

    response = await client.post(
        "/api/v1/integrations/github/issues", json={"task_id": str(task.id)}
    )

    assert response.status_code == 201
    assert response.json()["number"] == 7
    assert recorder.json_body(0)["title"] == "Ship it"


async def test_github_router_404s_for_an_unknown_task(client: AsyncClient) -> None:
    recorder = Recorder()
    fake = GitHubClient(TOKEN, "owner/name", transport=recorder.transport)
    app.dependency_overrides[get_github_client] = lambda: fake

    response = await client.post(
        "/api/v1/integrations/github/issues", json={"task_id": str(uuid.uuid4())}
    )

    assert response.status_code == 404
    assert recorder.requests == []  # nothing was sent to GitHub


async def test_github_router_reports_an_upstream_failure_as_502(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A GitHub outage is not Chiro's fault, and the status should say so."""
    task = await TaskService(db_session).create_task(TaskCreate(title="Ship it"))
    recorder = Recorder({"/issues": httpx.Response(500, text="boom")})
    fake = GitHubClient(TOKEN, "owner/name", transport=recorder.transport)
    app.dependency_overrides[get_github_client] = lambda: fake

    response = await client.post(
        "/api/v1/integrations/github/issues", json={"task_id": str(task.id)}
    )

    assert response.status_code == 502


# --------------------------------------------------------------------------
# Notion
# --------------------------------------------------------------------------
def test_notion_client_refuses_to_be_constructed_without_credentials() -> None:
    with pytest.raises(NotionError):
        NotionClient("", "database-id")
    with pytest.raises(NotionError):
        NotionClient("secret_token", "")


def test_notion_client_never_renders_its_token() -> None:
    client = NotionClient("secret_notion_token", "db-1")
    assert "secret_notion_token" not in repr(client)


async def test_create_page_uses_the_configured_title_column() -> None:
    recorder = Recorder({"/pages": httpx.Response(200, json={"id": "p1", "url": "u"})})
    client = NotionClient(
        "secret_notion_token",
        "db-1",
        title_property="Judul",
        transport=recorder.transport,
    )

    await client.create_page(title="Belajar UAS", body=["Status: todo"])

    payload = recorder.json_body(0)
    assert payload["parent"] == {"database_id": "db-1"}
    assert "Judul" in payload["properties"]
    assert payload["children"][0]["paragraph"]["rich_text"][0]["text"]["content"] == (
        "Status: todo"
    )


def test_page_title_is_read_by_type_not_by_column_name() -> None:
    """A database that names its title column something else still reads."""
    page = PageRef.from_api(
        {
            "id": "p1",
            "url": "https://notion.so/p1",
            "properties": {
                "Judul": {"type": "title", "title": [{"plain_text": "Belajar UAS"}]},
                "Status": {"type": "status"},
            },
        }
    )
    assert page.title == "Belajar UAS"


async def test_query_database_returns_pages() -> None:
    recorder = Recorder(
        {
            "/query": httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "id": "p1",
                            "url": "https://notion.so/p1",
                            "properties": {
                                "Name": {"type": "title", "title": [{"plain_text": "A"}]}
                            },
                        }
                    ]
                },
            )
        }
    )
    client = NotionClient("secret_notion_token", "db-1", transport=recorder.transport)

    pages = await client.query_database()

    assert [page.title for page in pages] == ["A"]
    assert recorder.requests[0].headers["Notion-Version"]


async def test_notion_adapter_sends_the_task_details_as_blocks(
    db_session: AsyncSession,
) -> None:
    task = await TaskService(db_session).create_task(TaskCreate(title="Belajar UAS"))
    recorder = Recorder({"/pages": httpx.Response(200, json={"id": "p1", "url": "u"})})
    client = NotionClient("secret_notion_token", "db-1", transport=recorder.transport)

    await NotionAdapter(client).append_task(task)

    payload = recorder.json_body(0)
    contents = [
        block["paragraph"]["rich_text"][0]["text"]["content"]
        for block in payload["children"]
    ]
    assert any(str(task.id) in line for line in contents)
    assert any(line.startswith("Status:") for line in contents)


# --------------------------------------------------------------------------
# Google Calendar
# --------------------------------------------------------------------------
def test_calendar_client_names_what_is_missing() -> None:
    with pytest.raises(CalendarError) as caught:
        CalendarClient(client_id="", client_secret="s", refresh_token="r")
    assert "client id" in str(caught.value)


def test_all_day_events_end_the_day_after_they_start() -> None:
    """Google treats the end date as exclusive; a same-day end is dropped."""
    span = all_day_span(date(2026, 9, 20))
    assert span == {"start": {"date": "2026-09-20"}, "end": {"date": "2026-09-21"}}


def _calendar_client(recorder: Recorder) -> CalendarClient:
    return CalendarClient(
        calendar_id="primary",
        client_id="cid",
        client_secret="csecret",
        refresh_token="rtoken",
        transport=recorder.transport,
    )


async def test_the_token_is_exchanged_once_and_reused() -> None:
    """Re-fetching a token on every call is a real, silent rate-limit bug."""
    recorder = Recorder(
        {
            "oauth2": httpx.Response(200, json={"access_token": "at", "expires_in": 3600}),
            "/events": httpx.Response(200, json={"items": []}),
        }
    )
    client = _calendar_client(recorder)

    await client.upcoming_events(days=7)
    await client.upcoming_events(days=7)

    token_calls = [url for url in recorder.urls if "oauth2" in url]
    assert len(token_calls) == 1
    event_calls = [r for r in recorder.requests if "/events" in str(r.url)]
    assert event_calls[0].headers["Authorization"] == "Bearer at"


async def test_the_token_request_is_form_encoded() -> None:
    """OAuth2 token endpoints do not accept JSON."""
    recorder = Recorder(
        {"oauth2": httpx.Response(200, json={"access_token": "at", "expires_in": 3600})}
    )
    client = _calendar_client(recorder)

    await client.access_token()

    request = recorder.requests[0]
    assert request.headers["Content-Type"] == "application/x-www-form-urlencoded"
    assert "grant_type=refresh_token" in recorder.bodies[0]
    assert "refresh_token=rtoken" in recorder.bodies[0]


async def test_create_event_sends_an_all_day_event() -> None:
    recorder = Recorder(
        {
            "oauth2": httpx.Response(200, json={"access_token": "at", "expires_in": 3600}),
            "/events": httpx.Response(
                200,
                json={
                    "id": "e1",
                    "summary": "Submit report",
                    "start": {"date": "2026-09-20"},
                    "end": {"date": "2026-09-21"},
                },
            ),
        }
    )
    client = _calendar_client(recorder)

    event = await client.create_event(summary="Submit report", day=date(2026, 9, 20))

    assert event.id == "e1"
    assert event.start == "2026-09-20"
    payload = json.loads(recorder.bodies[-1])
    assert payload["start"] == {"date": "2026-09-20"}
    assert payload["end"] == {"date": "2026-09-21"}


async def test_a_rejected_calendar_call_is_a_typed_error() -> None:
    recorder = Recorder(
        {
            "oauth2": httpx.Response(200, json={"access_token": "at", "expires_in": 3600}),
            "/events": httpx.Response(401, text="Invalid Credentials"),
        }
    )
    client = _calendar_client(recorder)

    with pytest.raises(CalendarError):
        await client.upcoming_events(days=1)


async def test_delete_tolerates_the_empty_204_body() -> None:
    recorder = Recorder(
        {
            "oauth2": httpx.Response(200, json={"access_token": "at", "expires_in": 3600}),
            "/events/e1": httpx.Response(204),
        }
    )
    client = _calendar_client(recorder)

    assert await client.delete_event("e1") is True


async def test_a_task_without_a_due_date_is_not_scheduled(
    db_session: AsyncSession,
) -> None:
    """There is no day to put it on, and inventing one would be a guess."""
    task = await TaskService(db_session).create_task(TaskCreate(title="Someday"))
    recorder = Recorder()
    adapter = CalendarAdapter(_calendar_client(recorder))

    assert await adapter.schedule_task(task) is None
    assert recorder.requests == []


async def test_a_task_with_a_due_date_becomes_an_event(
    db_session: AsyncSession,
) -> None:
    due = date.today() + timedelta(days=3)
    task = await TaskService(db_session).create_task(
        TaskCreate(title="Submit report", due_date=due)
    )
    recorder = Recorder(
        {
            "oauth2": httpx.Response(200, json={"access_token": "at", "expires_in": 3600}),
            "/events": httpx.Response(200, json={"id": "e1", "summary": "Submit report"}),
        }
    )
    adapter = CalendarAdapter(_calendar_client(recorder))

    event = await adapter.schedule_task(task)

    assert event is not None
    payload = json.loads(recorder.bodies[-1])
    assert payload["summary"] == "Submit report"
    assert str(task.id) in payload["description"]
    assert payload["start"]["date"] == due.isoformat()


async def test_calendar_router_is_hidden_until_enabled(client: AsyncClient) -> None:
    assert (
        await client.get("/api/v1/integrations/calendar/events")
    ).status_code == 404


# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------
def test_integrations_are_off_by_default() -> None:
    settings = Settings()
    assert settings.github_enabled is False
    assert settings.notion_enabled is False
    assert settings.calendar_enabled is False


def test_secrets_are_kept_out_of_the_settings_repr() -> None:
    """Settings get logged at startup; a credential must not ride along (spec 25)."""
    settings = Settings(
        github_token="ghp_secret",
        notion_token="secret_notion",
        calendar_client_secret="csecret",
        calendar_refresh_token="rtoken",
        llm_api_key="sk-secret",
        postgres_password="dbpassword",
    )

    rendered = repr(settings)

    for secret in (
        "ghp_secret",
        "secret_notion",
        "csecret",
        "rtoken",
        "sk-secret",
        "dbpassword",
    ):
        assert secret not in rendered


def test_github_adapter_is_exported_from_its_package() -> None:
    from infrastructure.calendar import CalendarAdapter as ExportedCalendar
    from infrastructure.github import GitHubAdapter as ExportedGitHub
    from infrastructure.notion import NotionAdapter as ExportedNotion

    assert ExportedGitHub is GitHubAdapter
    assert ExportedNotion is NotionAdapter
    assert ExportedCalendar is CalendarAdapter


def test_decimal_values_do_not_leak_into_issue_bodies() -> None:
    """A guard against floats creeping in through a task's numeric fields."""

    class FakeTask:
        id = uuid.uuid4()
        title = "t"
        description = None
        due_date = None
        tags: list[str] = []

        class status:  # noqa: N801
            value = "todo"

        class priority:  # noqa: N801
            value = "medium"

        estimated_minutes = Decimal("60")

    body = issue_body_for_task(FakeTask())  # type: ignore[arg-type]
    assert "60" not in body
