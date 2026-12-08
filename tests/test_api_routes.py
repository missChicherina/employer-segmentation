
"""Проверка сохранения публичных маршрутов FastAPI."""

from fastapi.testclient import TestClient

from main import app
from api import (
    system,
    imports,
    employers,
    analysis,
    results,
    analytics,
)


EXPECTED = {
    ("GET", "/"),
    ("GET", "/api/health"),
    ("GET", "/api/db-health"),
    ("POST", "/api/imports"),
    ("GET", "/api/batches"),
    ("POST", "/api/batches/{batch_id}/segment"),
    ("POST", "/api/batches/{batch_id}/cluster"),
    ("GET", "/api/runs/{run_id}/results"),
    ("GET", "/api/runs/{run_id}/clusters"),
    ("GET", "/api/runs/{run_id}/analytics"),
    ("GET", "/api/employers"),
    ("GET", "/api/analysis-runs"),
}


def test_public_routes_preserved():
    """Проверяем зарегистрированные API через OpenAPI."""
    schema = app.openapi()

    registered = {
        (method.upper(), path)
        for path, operations in schema["paths"].items()
        for method in operations
        if method.upper() in {
            "GET", "POST", "PUT", "PATCH", "DELETE"
        }
    }

    missing = EXPECTED - registered

    assert not missing, (
        f"Отсутствуют API: {sorted(missing)}"
    )


def test_no_duplicate_endpoint_handlers():
    """Проверяем дубликаты в исходных APIRouter."""
    routers = (
        system.router,
        imports.router,
        employers.router,
        analysis.router,
        results.router,
        analytics.router,
    )

    registered = []

    for router in routers:
        for route in router.routes:
            path = getattr(route, "path", None)
            methods = getattr(route, "methods", None)

            if path is None or methods is None:
                continue

            for method in methods:
                registered.append((method, path))

    assert len(registered) == len(set(registered)), (
        "Обнаружены повторяющиеся маршруты."
    )


def test_dashboard_is_accessible():
    """Проверяем маршрут, исключенный из OpenAPI."""
    client = TestClient(app)

    response = client.get("/dashboard")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
