"""API contract tests without accessing PostgreSQL."""
from fastapi.testclient import TestClient
import api.employer_cards as employer_cards
from main import app

client = TestClient(app)


def test_endpoint_registered():
    assert "/api/batches/{batch_id}/employers/{inn}" in app.openapi()["paths"]


def test_success(monkeypatch):
    called = {}

    def fake_service(batch_id, inn, run_id):
        called.update(batch_id=batch_id, inn=inn, run_id=run_id)
        return {"inn": inn, "batch_id": batch_id, "registration_date": None}

    monkeypatch.setattr(employer_cards, "get_employer_card", fake_service)
    response = client.get("/api/batches/6/employers/0229951687?run_id=8")
    assert response.status_code == 200
    assert called == {"batch_id": 6, "inn": "0229951687", "run_id": 8}
    assert response.json()["registration_date"] is None


def test_bad_inn_is_rejected():
    response = client.get("/api/batches/6/employers/123")
    assert response.status_code == 422


def test_missing_employer(monkeypatch):
    def fake_service(*_):
        raise LookupError("Работодатель не найден.")
    monkeypatch.setattr(employer_cards, "get_employer_card", fake_service)
    response = client.get("/api/batches/6/employers/0229951687")
    assert response.status_code == 404


def test_incomplete_run(monkeypatch):
    def fake_service(*_):
        raise ValueError("Расчет еще не завершен.")
    monkeypatch.setattr(employer_cards, "get_employer_card", fake_service)
    response = client.get("/api/batches/6/employers/0229951687?run_id=8")
    assert response.status_code == 409
