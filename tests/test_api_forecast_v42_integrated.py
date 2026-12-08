"""Integration contract for real v41 PostgreSQL shape on isolated in-memory SQLite.

Does not import or alter the user's database.
"""
import importlib
import sys
import types
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine,text
from sqlalchemy.pool import StaticPool


@pytest.fixture
def isolated(monkeypatch, tmp_path):
    db=types.ModuleType('database')
    db.engine=create_engine('sqlite+pysqlite:///:memory:',poolclass=StaticPool,
                            connect_args={'check_same_thread':False})
    monkeypatch.setitem(sys.modules,'database',db)
    module_names=('services.outcome_service','services.forecast_gate_v42','api.forecast_gate_v42')
    for name in module_names:sys.modules.pop(name,None)
    with db.engine.begin() as conn:
        conn.execute(text('CREATE TABLE import_batch (batch_id INTEGER PRIMARY KEY, source_name TEXT, snapshot_date DATE, status TEXT, imported_at TIMESTAMP)'))
        conn.execute(text('CREATE TABLE employer (employer_id INTEGER PRIMARY KEY, inn TEXT, name TEXT, ogrn TEXT)'))
        conn.execute(text('CREATE TABLE employer_observation (observation_id INTEGER PRIMARY KEY, employer_id INTEGER, batch_id INTEGER, sme_category TEXT, employee_count INTEGER, employee_year INTEGER, okved_code TEXT, region_code TEXT, registration_date DATE, annual_income NUMERIC, income_year INTEGER)'))
        conn.execute(text('CREATE TABLE outcome_import_audit (import_id INTEGER PRIMARY KEY, batch_id INTEGER, sha256 TEXT, is_demo BOOLEAN, record_count INTEGER, b2b_count INTEGER, payroll_count INTEGER, pending_count INTEGER, won_count INTEGER, lost_count INTEGER, late_snapshot_count INTEGER, created_at TIMESTAMP)'))
        conn.execute(text('CREATE TABLE outcome_source_review (import_id INTEGER PRIMARY KEY, decision TEXT, evidence_ref TEXT, reviewed_by TEXT, reviewer_role TEXT, reviewed_at TIMESTAMP)'))
        conn.execute(text('CREATE TABLE business_outcome (outcome_id INTEGER PRIMARY KEY, batch_id INTEGER, employer_id INTEGER, import_id INTEGER, scenario TEXT, contact_date DATE, status TEXT, result_date DATE, document_ref TEXT, result_document_ref TEXT, created_at TIMESTAMP)'))
        conn.execute(text('CREATE TABLE historical_batch_source (batch_id INTEGER PRIMARY KEY, source_url TEXT, snapshot_date DATE, reporting_year INTEGER, source_index_verified BOOLEAN, verification_method TEXT, cohort_size INTEGER, matched_count INTEGER, member_count INTEGER, sample_sha256 TEXT, created_at TIMESTAMP)'))
        conn.execute(text("INSERT INTO import_batch (batch_id,source_name,snapshot_date,status) VALUES (6,'sample.csv','2026-11-10','COMPLETED')"))
        conn.execute(text("INSERT INTO employer (employer_id,inn,name) VALUES (1,'1234567890','Company A'),(2,'0987654321','Company B')"))
        conn.execute(text("INSERT INTO employer_observation (observation_id,employer_id,batch_id,sme_category,employee_count,employee_year,okved_code,region_code) VALUES (1,1,6,'MICRO',9,2025,'46.90','50'),(2,2,6,'MICRO',5,2025,'52.21','13')"))
        conn.execute(text("INSERT INTO outcome_import_audit (import_id,batch_id,sha256,is_demo,record_count,b2b_count,payroll_count,pending_count,won_count,lost_count,late_snapshot_count) VALUES (1,6,'fake',1,1,0,1,0,1,0,0),(2,6,'fake2',0,1,0,1,0,1,0,0)"))
        conn.execute(text("INSERT INTO outcome_source_review (import_id,decision,evidence_ref) VALUES (1,'REVIEWED','training doc'),(2,'REVIEWED','CRM record')"))
        conn.execute(text("INSERT INTO business_outcome (outcome_id,batch_id,employer_id,import_id,scenario,contact_date,status,result_date,document_ref,result_document_ref) VALUES (1,6,1,1,'PAYROLL','2026-11-12','WON','2026-11-14','demo','demo'),(2,6,2,2,'PAYROLL','2026-11-15','WON','2026-11-16','crm','crm')"))
    api=importlib.import_module('api.forecast_gate_v42')
    monkeypatch.setattr(api, 'LOCAL_FNS_DIR', tmp_path / 'empty_history')
    yield api,db.engine
    for name in module_names:sys.modules.pop(name,None)
    db.engine.dispose()


def test_payroll_adapter_uses_employer_id_and_never_verifies_publication(isolated):
    api,_=isolated
    records,limitations=api._payroll_rows()
    assert len(records)==2
    assert {row['inn'] for row in records}=={'1234567890','0987654321'}
    assert any(row['is_demo'] is True for row in records)
    assert all(row['features_verified_prior'] is False for row in records)
    assert limitations


def test_api_reports_and_experiments_blocked_without_verified_history(isolated):
    api,_=isolated
    app=FastAPI();app.include_router(api.router)
    client=TestClient(app)
    a=client.get('/api/v42/payroll-readiness')
    assert a.status_code==200,a.text
    assert a.json()['training_allowed'] is False
    assert a.json()['total_eligible']==0
    assert 'eligible_rows' not in a.json()
    b=client.get('/api/v42/transition-readiness')
    assert b.status_code==200,b.text
    assert b.json()['training_allowed'] is False
    assert b.json()['eligible_samples']==0
    assert 'samples' not in b.json()
    assert client.get('/api/v42/payroll-experiment').status_code==409
    assert client.get('/api/v42/transition-experiment').status_code==409


def test_route_registration_from_supplied_main_file():
    from pathlib import Path
    source=(Path(__file__).resolve().parents[1]/'main.py').read_text(encoding='utf-8')
    assert 'forecast_gate_v42.router' in source
    assert 'forecast_gate_v42' in source
