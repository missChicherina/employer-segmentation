"""V18: saved K-means display and alignment with RULES on SQLite."""
import importlib
import sys
import types
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]

@pytest.fixture()
def dashboard(monkeypatch):
    database = types.ModuleType('database')
    database.engine = create_engine('sqlite+pysqlite:///:memory:',
        poolclass=StaticPool, connect_args={'check_same_thread':False})
    monkeypatch.syspath_prepend(str(ROOT))
    monkeypatch.setitem(sys.modules, 'database', database)
    for name in ('services.cluster_showcase_service', 'api.cluster_showcase'):
        sys.modules.pop(name, None)
    svc = importlib.import_module('services.cluster_showcase_service')
    api = importlib.import_module('api.cluster_showcase')
    with database.engine.begin() as db:
        db.execute(text('CREATE TABLE import_batch (batch_id INTEGER PRIMARY KEY, source_name TEXT, snapshot_date DATE, status TEXT, imported_at TIMESTAMP)'))
        db.execute(text('CREATE TABLE analysis_run (run_id INTEGER PRIMARY KEY, batch_id INTEGER, rule_set_id INTEGER, method TEXT, parameters_json JSON, status TEXT, started_at TIMESTAMP, completed_at TIMESTAMP)'))
        db.execute(text('CREATE TABLE employer_observation (observation_id INTEGER PRIMARY KEY, employer_id INTEGER, batch_id INTEGER, sme_category TEXT, employee_count INTEGER, employee_year INTEGER, okved_code TEXT, region_code TEXT, registration_date DATE, annual_income NUMERIC, income_year INTEGER)'))
        db.execute(text('CREATE TABLE cluster_result (cluster_result_id INTEGER PRIMARY KEY, run_id INTEGER, observation_id INTEGER, cluster_number INTEGER, distance_to_centroid FLOAT)'))
        db.execute(text('CREATE TABLE segment_result (segment_result_id INTEGER PRIMARY KEY, run_id INTEGER, observation_id INTEGER, segment_code TEXT, result_status TEXT, explanation TEXT)'))
        db.execute(text("INSERT INTO import_batch (batch_id,source_name,snapshot_date,status) VALUES (6,'fns.csv','2026-11-10','COMPLETED')"))
        db.exec_driver_sql('INSERT INTO analysis_run (run_id,batch_id,method,parameters_json,status) VALUES (9,6,\'KMEANS\',\'{"centers_employee_count_approx":[1.2,5,27],"excluded":{"missing_headcount":1}}\',\'COMPLETED\'), (8,6,\'RULES\',\'{}\',\'COMPLETED\'), (7,6,\'RULES\',\'{}\',\'FAILED\'), (10,7,\'RULES\',\'{}\',\'COMPLETED\')')
        db.execute(text("INSERT INTO employer_observation (observation_id,employer_id,batch_id,sme_category,employee_count,okved_code,region_code) VALUES (1,1,6,'MICRO',1,'52.21','13'),(2,2,6,'MICRO',5,'52.21','13'),(3,3,6,'SMALL',40,'62.01','77'),(4,4,6,'MICRO',NULL,'01.01','01')"))
        db.execute(text('INSERT INTO cluster_result VALUES (1,9,1,0,.1),(2,9,2,1,.1),(3,9,3,2,.1)'))
        db.execute(text("INSERT INTO segment_result VALUES (1,8,1,'S1','ASSIGNED',''),(2,8,2,'S1','ASSIGNED',''),(3,8,3,'S2','ASSIGNED',''),(4,8,4,NULL,'MISSING_DATA','')"))
    yield svc, api
    for name in ('services.cluster_showcase_service', 'api.cluster_showcase'):
        sys.modules.pop(name, None)
    database.engine.dispose()


def test_run_filters(dashboard):
    svc,_ = dashboard
    result = svc.list_runs(6)
    assert [(x['run_id'],x['method']) for x in result['runs']] == [(9,'KMEANS'),(8,'RULES')]
    with pytest.raises(LookupError): svc.list_runs(999)


def test_stats_and_exact_cross_tab(dashboard):
    svc,_ = dashboard
    result = svc.cluster_details(9,8)
    assert result['total_clustered'] == 3
    assert [x['count'] for x in result['clusters']] == [1,1,1]
    assert result['comparison']['matched'] == 3
    assert result['comparison']['without_rules_match'] == 0
    assert result['comparison']['matrix'][0]['counts']['S1'] == 1
    assert result['comparison']['matrix'][2]['counts']['S2'] == 1
    assert len(result['samples']) == 3
    assert all(x['employee_count'] > 0 for x in result['samples'])


def test_invalid_cross_batch_and_read_only(dashboard):
    svc,_ = dashboard
    with pytest.raises(ValueError):svc.cluster_details(9,10)
    with pytest.raises(ValueError):svc.cluster_details(9,7)
    with pytest.raises(LookupError):svc.cluster_details(8,8)
    assert svc.cluster_details(9)['comparison'] is None


def test_http_contract(dashboard):
    _, api = dashboard
    app = FastAPI();app.include_router(api.router)
    client = TestClient(app)
    assert client.get('/api/cluster-showcase/batches/6/runs').status_code == 200
    response=client.get('/api/cluster-showcase/runs/9?rules_id=8')
    assert response.status_code == 200 and response.json()['total_clustered'] == 3
    assert client.get('/api/cluster-showcase/runs/9?rules_id=10').status_code == 400
    assert client.get('/api/cluster-showcase/runs/404').status_code == 404
