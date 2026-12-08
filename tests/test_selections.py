"""Контрактные тесты нового API без обращения к PostgreSQL."""
from fastapi.testclient import TestClient

from main import app
from api import selections
from services import selection_service as service

client = TestClient(app)


def test_routes_in_openapi():
    paths = app.openapi()["paths"]
    for path in ("/api/selections", "/api/selections/{selection_id}",
                 "/api/selections/{selection_id}/employers",
                 "/api/selections/{selection_id}/employers/{inn}",
                 "/api/selections/{selection_id}/export"):
        assert path in paths, path


def test_create_selection(monkeypatch):
    monkeypatch.setattr(
        selections.service, "create_selection",
        lambda batch_id, run_id, scenario, title: {
            "selection_id": 1, "batch_id": batch_id, "run_id": run_id,
            "scenario": scenario, "title": title
        }
    )
    response = client.post("/api/selections", json={
        "batch_id": 6, "run_id": 8, "scenario": "B2B", "title": "Регион 52"
    })
    assert response.status_code == 201
    assert response.json()["run_id"] == 8


def test_invalid_create_parameters():
    response = client.post("/api/selections", json={
        "batch_id": -1, "run_id": 8, "scenario": "B2B", "title": "Тест"
    })
    assert response.status_code == 422


def test_reject_unknown_scenario(monkeypatch):
    def fail(*args):
        raise ValueError("Неизвестный сценарий подборки.")
    monkeypatch.setattr(selections.service, "create_selection", fail)
    response = client.post("/api/selections", json={
        "batch_id": 6, "run_id": 8, "scenario": "UNKNOWN", "title": "Тест"
    })
    assert response.status_code == 422


def test_read_list(monkeypatch):
    monkeypatch.setattr(selections.service, "list_selections",
                        lambda: [{"selection_id": 9, "count": 0}])
    response = client.get("/api/selections")
    assert response.status_code == 200
    assert response.json()[0]["selection_id"] == 9


def test_missing_selection_is_not_missing_route(monkeypatch):
    def fail(_):
        raise LookupError("Подборка не найдена.")
    monkeypatch.setattr(selections.service, "get_selection", fail)
    response = client.get("/api/selections/123")
    assert response.status_code == 404
    assert response.json()["detail"] == "Подборка не найдена."


def test_add_inn(monkeypatch):
    monkeypatch.setattr(
        selections.service, "add_employer",
        lambda selection_id, inn: {"selection_id": selection_id, "inn": inn, "added": True}
    )
    response = client.post(
        "/api/selections/1/employers", json={"inn": "0229951687"}
    )
    assert response.status_code == 200
    assert response.json()["inn"] == "0229951687"


def test_invalid_inn_rejected():
    response = client.post("/api/selections/1/employers", json={"inn": "123"})
    assert response.status_code == 422


def test_delete_employer(monkeypatch):
    monkeypatch.setattr(selections.service, "remove_employer",
                        lambda selection_id, inn: {"removed": True})
    response = client.delete("/api/selections/1/employers/0229951687")
    assert response.status_code == 200
    assert response.json() == {"removed": True}


def test_export_csv(monkeypatch):
    monkeypatch.setattr(selections.service, "selection_csv",
                        lambda selection_id: "\ufeffИНН;Название\r\n0229951687;Тест\r\n")
    response = client.get("/api/selections/1/export")
    assert response.status_code == 200
    assert "attachment" in response.headers["content-disposition"]
    assert response.content.startswith(b"\xef\xbb\xbf")


def test_csv_formula_injection_prevention():
    for value in ["=1+1", "+SUM(A1:A2)", "-2+3", "@cmd", "\t=1"]:
        assert service._csv_safe(value).startswith("'")
    assert service._csv_safe("0229951687") == "0229951687"
    assert service._csv_safe(None) == ""
