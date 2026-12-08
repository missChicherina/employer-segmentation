"""V23. K-means and Ward research comparison without PostgreSQL."""
import importlib
import sys
import types
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

ROOT = Path(__file__).resolve().parents[1]

@pytest.fixture()
def module_pair(monkeypatch):
    database = types.ModuleType("database")
    database.engine = create_engine("sqlite+pysqlite:///:memory:", poolclass=StaticPool,
        connect_args={"check_same_thread": False})
    monkeypatch.syspath_prepend(str(ROOT))
    monkeypatch.setitem(sys.modules, "database", database)
    for module in ("services.clustering_comparison_service", "api.clustering_comparison"):
        sys.modules.pop(module, None)
    service = importlib.import_module("services.clustering_comparison_service")
    api = importlib.import_module("api.clustering_comparison")
    with database.engine.begin() as db:
        db.execute(text("CREATE TABLE import_batch (batch_id INTEGER PRIMARY KEY, source_name TEXT, snapshot_date DATE, status TEXT, imported_at TIMESTAMP)"))
        db.execute(text("CREATE TABLE analysis_run (run_id INTEGER PRIMARY KEY, batch_id INTEGER, rule_set_id INTEGER, method TEXT, parameters_json JSON, status TEXT, started_at TIMESTAMP, completed_at TIMESTAMP)"))
        db.execute(text("CREATE TABLE employer_observation (observation_id INTEGER PRIMARY KEY, employer_id INTEGER, batch_id INTEGER, sme_category TEXT, employee_count INTEGER, employee_year INTEGER, okved_code TEXT, region_code TEXT, registration_date DATE, annual_income NUMERIC, income_year INTEGER)"))
        db.execute(text("CREATE TABLE cluster_result (cluster_result_id INTEGER PRIMARY KEY, run_id INTEGER, observation_id INTEGER, cluster_number INTEGER, distance_to_centroid FLOAT)"))
        db.execute(text("INSERT INTO import_batch (batch_id,source_name,snapshot_date,status) VALUES (6,'fns.csv','2026-11-10','COMPLETED')"))
        db.execute(text("INSERT INTO analysis_run (run_id,batch_id,method,parameters_json,status) VALUES (9,6,'KMEANS','{}','COMPLETED'),(8,6,'RULES','{}','COMPLETED')"))
        records = [(1,1,0),(2,1,0),(3,2,0),(4,6,1),(5,8,1),(6,10,1),(7,31,2),(8,41,2),(9,101,2)]
        for oid,count,group in records:
            db.execute(text("INSERT INTO employer_observation (observation_id,employer_id,batch_id,sme_category,employee_count) VALUES (:oid,:oid,6,'MICRO',:count)"), {"oid":oid,"count":count})
            db.execute(text("INSERT INTO cluster_result (cluster_result_id,run_id,observation_id,cluster_number) VALUES (:oid,9,:oid,:group)"), {"oid":oid,"group":group})
    yield service, api
    for module in ("services.clustering_comparison_service", "api.clustering_comparison"):
        sys.modules.pop(module, None)
    database.engine.dispose()


def test_comparison_same_observations(module_pair):
    svc,_ = module_pair
    data = svc.compare_saved_run(9)
    assert data["total"] == 9 and data["k"] == 3
    assert sum(x["organizations"] for x in data["ward"]["profiles"]) == 9
    assert sum(sum(row["ward_counts"].values()) for row in data["matrix"]) == 9
    assert len(data["ward_clusters"]) == 3
    assert -1 <= data["adjusted_rand_index"] <= 1
    assert -1 <= data["ward"]["silhouette"] <= 1
    assert -1 <= data["kmeans"]["silhouette"] <= 1


def test_deterministic_read_only(module_pair):
    svc,_ = module_pair
    a = svc.compare_saved_run(9)
    b = svc.compare_saved_run(9)
    assert a == b


def test_wrong_run_and_api(module_pair):
    svc,api = module_pair
    with pytest.raises(LookupError): svc.compare_saved_run(8)
    app = FastAPI();app.include_router(api.router)
    client = TestClient(app)
    assert client.get('/api/clustering-comparison/runs/9').status_code == 200
    assert client.get('/api/clustering-comparison/runs/8').status_code == 404


def test_invalid_data(module_pair):
    svc,_ = module_pair
    with pytest.raises(ValueError): svc.compare_vectors([1,2,3,4],[1,2,3,4],[0,1,1,1],3)
    with pytest.raises(ValueError): svc.compare_vectors([1,2,3,3],[1,2,3,4],[0,0,1,2],3)
    with pytest.raises(ValueError): svc.compare_vectors([1,2,3],[1,2,3],[0,1,2],3)
