"""SQL-backed history contract and guardrail tests, no external services required."""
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
def audit(monkeypatch):
    db = types.ModuleType('database')
    db.engine = create_engine('sqlite+pysqlite:///:memory:', poolclass=StaticPool,
                              connect_args={'check_same_thread':False})
    monkeypatch.syspath_prepend(str(ROOT))
    monkeypatch.setitem(sys.modules, 'database', db)
    for name in ('services.history_audit_service', 'api.history_audit'):
        sys.modules.pop(name, None)
    svc = importlib.import_module('services.history_audit_service')
    api = importlib.import_module('api.history_audit')
    with db.engine.begin() as conn:
        conn.execute(text('CREATE TABLE import_batch (batch_id INTEGER PRIMARY KEY, source_name TEXT, snapshot_date DATE, status TEXT, imported_at TIMESTAMP)'))
        conn.execute(text('CREATE TABLE employer (employer_id INTEGER PRIMARY KEY, inn TEXT, name TEXT, ogrn TEXT)'))
        conn.execute(text('CREATE TABLE employer_observation (observation_id INTEGER PRIMARY KEY, employer_id INTEGER, batch_id INTEGER, sme_category TEXT, employee_count INTEGER, employee_year INTEGER, okved_code TEXT, region_code TEXT, registration_date DATE, annual_income NUMERIC, income_year INTEGER)'))
        conn.execute(text("INSERT INTO import_batch (batch_id,source_name,snapshot_date,status) VALUES (1,'2024.csv','2024-11-10','COMPLETED'),(2,'2025.csv','2025-11-10','COMPLETED'),(3,'2025b.csv','2025-11-10','COMPLETED'),(4,'bad.csv','2026-11-10','FAILED')"))
        conn.execute(text("INSERT INTO employer (employer_id,inn,name) VALUES (1,'1111111111','Первый'),(2,'2222222222','Второй'),(3,'3333333333','Третий'),(4,'4444444444','Четвертый')"))
        conn.execute(text("INSERT INTO employer_observation (observation_id,employer_id,batch_id,sme_category,employee_count,employee_year) VALUES (1,1,1,'MICRO',10,2023),(2,2,1,'MICRO',10,2023),(3,3,1,'MICRO',NULL,NULL),(4,1,2,'SMALL',20,2024),(5,2,2,'MICRO',11,2023),(6,3,2,'MICRO',NULL,NULL),(7,4,2,'MICRO',3,2024),(8,1,3,'MICRO',15,2024)"))
    yield svc, api
    for name in ('services.history_audit_service', 'api.history_audit'):
        sys.modules.pop(name, None)
    db.engine.dispose()


def test_real_year_transitions_separate_from_same_year(audit):
    svc,_ = audit
    result = svc.compare_batches(1,2)
    assert result['matched_inn'] == 3
    assert result['only_later'] == 1
    assert result['paired_different_employee_year'] == 1
    assert result['paired_same_employee_year'] == 1
    assert result['paired_without_comparable_employee_year'] == 1
    row = next(x for x in result['transitions'] if x['from'] == 'S1')
    assert row['counts']['S2'] == 1
    assert result['examples'][0]['delta_employees'] == 10
    assert result['sufficient_for_future_prediction'] is False


def test_no_fake_history_or_failed_batch(audit):
    svc,_=audit
    for a,b in [(1,1),(2,3),(2,1),(1,4)]:
        with pytest.raises(ValueError): svc.compare_batches(a,b)
    with pytest.raises(LookupError): svc.compare_batches(1,99)


def test_source_catalog_official_links_not_claimed_integrated(audit):
    svc,_=audit
    items=svc.source_catalog()['sources']
    assert len(items)==5
    assert all(x['url'].startswith('https://') for x in items)
    assert all(x['status'] for x in items)
    assert 'не реализована' in items[1]['status']


def test_api_readonly_http_and_errors(audit):
    _,api=audit
    app=FastAPI();app.include_router(api.router)
    client=TestClient(app)
    assert client.get('/api/history-audit/sources').status_code==200
    result=client.get('/api/history-audit/compare?earlier_id=1&later_id=2')
    assert result.status_code==200 and result.json()['matched_inn']==3
    assert client.get('/api/history-audit/compare?earlier_id=2&later_id=1').status_code==400
    assert client.get('/api/history-audit/compare?earlier_id=1&later_id=99').status_code==404
