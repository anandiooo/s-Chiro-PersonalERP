"""Integration tests for the finance API router."""

from __future__ import annotations

from datetime import date

from httpx import AsyncClient


async def test_health_endpoint(client: AsyncClient) -> None:
    resp = await client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] in {"ok", "degraded"}
    assert "database" in body
    assert "X-Correlation-ID" in resp.headers


async def test_create_account_and_expense_flow(client: AsyncClient) -> None:
    # Create account.
    resp = await client.post(
        "/api/v1/finance/accounts",
        json={"name": "Cash", "type": "cash", "currency": "IDR"},
    )
    assert resp.status_code == 201, resp.text
    account_id = resp.json()["id"]

    # Record an expense (the MVP: "catat makan 35 ribu").
    resp = await client.post(
        "/api/v1/finance/transactions/expense",
        json={"account_id": account_id, "amount": "35000", "category": "food"},
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["amount"] == "35000.00"
    assert resp.json()["transaction_type"] == "expense"

    # Verify via listing.
    resp = await client.get(f"/api/v1/finance/accounts/{account_id}/transactions")
    assert resp.status_code == 200
    assert len(resp.json()) == 1

    # Monthly summary reflects the expense.
    today = date.today()
    resp = await client.get(
        "/api/v1/finance/summary", params={"year": today.year, "month": today.month}
    )
    assert resp.status_code == 200
    assert resp.json()["total_expense"] == "35000.00"


async def test_summary_rejects_bad_month(client: AsyncClient) -> None:
    resp = await client.get(
        "/api/v1/finance/summary", params={"year": 2026, "month": 13}
    )
    assert resp.status_code == 422


async def test_expense_negative_amount_rejected(client: AsyncClient) -> None:
    resp = await client.post(
        "/api/v1/finance/accounts", json={"name": "Cash"}
    )
    account_id = resp.json()["id"]
    resp = await client.post(
        "/api/v1/finance/transactions/expense",
        json={"account_id": account_id, "amount": "-5"},
    )
    assert resp.status_code == 422
