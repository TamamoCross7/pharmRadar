from httpx import AsyncClient


async def test_health_endpoint(client: AsyncClient) -> None:
    response = await client.get("/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["database"] == "ok"


async def test_portal_home_page(client: AsyncClient) -> None:
    response = await client.get("/")
    assert response.status_code == 200
    assert "Pharm Intelligence" in response.text
