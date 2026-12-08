"""Regression tests for the split router/service boundary."""
from fastapi.testclient import TestClient
from main import app
from api import imports, employers, results

client = TestClient(app)


def test_batch_list_contract(monkeypatch):
    expected = [{"batch_id": 6, "source_name": "sample.csv", "snapshot_date": "2026-11-10", "status": "COMPLETED", "observations_count": 1000}]
    monkeypatch.setattr(imports, "list_import_batches", lambda: expected)
    response = client.get("/api/batches")
    assert response.status_code == 200
    assert response.json() == expected


def test_employers_missing_batch_404(monkeypatch):
    def absent(batch_id):
        raise LookupError("Загрузка не найдена.")
    monkeypatch.setattr(employers, "list_employers", absent)
    response = client.get("/api/employers?batch_id=999999")
    assert response.status_code == 404
    assert response.json()["detail"] == "Загрузка не найдена."


def test_results_missing_run_404(monkeypatch):
    def absent(run_id):
        raise LookupError("Расчет сегментации не найден.")
    monkeypatch.setattr(results, "read_segmentation_results", absent)
    response = client.get("/api/runs/999999/results")
    assert response.status_code == 404


def test_run_history_contract(monkeypatch):
    expected = [{"run_id": 8, "method": "RULES", "status": "COMPLETED", "started_at": "2026-11-10T00:00:00+00:00", "completed_at": "2026-11-10T00:01:00+00:00"}]
    monkeypatch.setattr(results, "list_analysis_runs", lambda batch_id: expected)
    response = client.get("/api/analysis-runs?batch_id=6")
    assert response.status_code == 200
    assert response.json() == expected
