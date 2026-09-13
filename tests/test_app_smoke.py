"""Application wiring smoke tests.

These guard the things that only break at composition time -- a router that stops
being included, a Pydantic model that cannot build a schema, a middleware that
blows up. They use the REAL app with no dependency overrides, so they also prove
the whole dependency graph imports and assembles.

They need no database: ``/health`` reports the database as unavailable rather than
failing, which is exactly what it is for.
"""

from __future__ import annotations

from apps.api.main import app
from httpx import ASGITransport, AsyncClient

# Routes that must exist. Each one has been lost or mis-prefixed at some point
# during development, which is why this list is explicit rather than a count.
REQUIRED_PATHS = (
    "/health",
    "/api/v1/agent/message",
    "/api/v1/finance/accounts",
    "/api/v1/finance/transactions/expense",
    "/api/v1/finance/transactions/income",
    "/api/v1/finance/transactions/transfer",
    "/api/v1/finance/summary",
    "/api/v1/finance/spending-by-category",
    "/api/v1/finance/anomalies",
    "/api/v1/projects",
    "/api/v1/projects/summary",
    "/api/v1/tasks",
    "/api/v1/tasks/overdue",
    "/api/v1/tasks/upcoming",
    "/api/v1/education/courses",
    "/api/v1/education/deadlines",
    "/api/v1/education/grades",
    "/api/v1/assets",
    "/api/v1/assets/summary",
    "/api/v1/inventory",
    "/api/v1/inventory/low-stock",
    "/api/v1/documents",
    "/api/v1/documents/search",
    "/api/v1/telegram/webhook",
)


def test_every_expected_route_is_registered() -> None:
    paths = set(app.openapi()["paths"])
    missing = [path for path in REQUIRED_PATHS if path not in paths]
    assert not missing, f"routes not registered: {missing}"


def test_openapi_schema_builds() -> None:
    """Schema generation validates every request/response model in one go."""
    schema = app.openapi()
    assert schema["info"]["title"] == "CHIRO"
    assert len(schema["paths"]) >= len(REQUIRED_PATHS)


async def test_health_answers_without_a_database() -> None:
    """The app must boot and answer even when PostgreSQL is unreachable.

    `database` is "connected" or "unavailable" depending on the environment; the
    contract is that the endpoint answers 200 and says which.
    """
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] in {"ok", "degraded"}
    assert body["database"] in {"connected", "unavailable"}


async def test_correlation_id_is_echoed_back() -> None:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get(
            "/health", headers={"X-Correlation-ID": "smoke-trace-123"}
        )

    assert response.headers["X-Correlation-ID"] == "smoke-trace-123"
