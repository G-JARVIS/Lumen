import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_openapi_schema_and_docs_render(client: AsyncClient) -> None:
    schema_res = await client.get("/openapi.json")
    assert schema_res.status_code == 200
    paths = schema_res.json()["paths"]
    for expected_path in (
        "/api/v1/auth/register",
        "/api/v1/auth/login",
        "/api/v1/auth/refresh",
        "/api/v1/auth/logout",
        "/api/v1/auth/me",
        "/api/v1/wallets",
        "/api/v1/wallets/{wallet_id}",
        "/api/v1/wallets/{wallet_id}/transfer",
        "/api/v1/wallets/{wallet_id}/transfer/preview",
        "/api/v1/categories",
        "/api/v1/transactions",
        "/api/v1/transactions/{transaction_id}",
        "/api/v1/budgets",
        "/api/v1/budgets/{budget_id}",
        "/api/v1/goals",
        "/api/v1/goals/{goal_id}",
        "/api/v1/goals/{goal_id}/contributions",
        "/api/v1/analytics/summary",
        "/api/v1/analytics/category-breakdown",
        "/api/v1/analytics/monthly-trend",
        "/api/v1/notifications",
        "/api/v1/notifications/{notification_id}/read",
    ):
        assert expected_path in paths

    docs_res = await client.get("/docs")
    assert docs_res.status_code == 200
    assert "Swagger UI" in docs_res.text
