"""V25 read-only dataset audit tests."""
import importlib
import sys
import types
from datetime import date
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def quality(monkeypatch):
    db = types.ModuleType('database')
    db.engine = create_engine('sqlite+pysqlite:///:memory:', poolclass=StaticPool,
                              connect_args={'check_same_thread': False})
    monkeypatch.syspath_prepend(str(ROOT))
    monkeypatch.setitem(sys.modules, 'database', db)
    names = ('services.data_quality_service', 'api.data_quality')
    for name in names:
        sys.modules.pop(name, None)
    with db.engine.begin() as conn:
        conn.execute(text('CREATE TABLE import_batch (batch_id INTEGER PRIMARY KEY, source_name TEXT, snapshot_date DATE, status TEXT, imported_at TIMESTAMP)'))
        conn.execute(text('CREATE TABLE employer (employer_id INTEGER PRIMARY KEY, inn TEXT, name TEXT, ogrn TEXT)'))
        conn.execute(text('CREATE TABLE employer_observation (observation_id INTEGER PRIMARY KEY, employer_id INTEGER, batch_id INTEGER, sme_category TEXT, employee_count INTEGER, employee_year INTEGER, okved_code TEXT, region_code TEXT, registration_date DATE, annual_income NUMERIC, income_year INTEGER)'))
        conn.execute(text("INSERT INTO import_batch (batch_id,source_name,snapshot_date,status) VALUES (6,'sample','2026-11-10','COMPLETED'),(7,'failed','2026-11-10','FAILED')"))
        conn.execute(text("INSERT INTO employer VALUES (1,'1234567890','ООО Альфа',NULL),(2,'0987654321','ООО Бета',NULL),(3,'1111111111','ООО Гамма',NULL),(4,'2222222222','ООО Дельта',NULL)"))
        conn.execute(text("INSERT INTO employer_observation (observation_id,employer_id,batch_id,sme_category,employee_count,employee_year,okved_code,region_code) VALUES (1,1,6,'MICRO',12,2025,'46.90','02'),(2,2,6,'MICRO',25,2025,'47.11','77'),(3,3,6,'SMALL',55,2025,NULL,NULL),(4,4,6,'MICRO',NULL,NULL,'43.21','50')"))
    svc = importlib.import_module('services.data_quality_service')
    api = importlib.import_module('api.data_quality')
    yield svc, api, db.engine
    for name in names:
        sys.modules.pop(name, None)
    db.engine.dispose()


def test_summary_counts_and_missing_fields(quality):
    svc, _, _ = quality
    result = svc.audit_batch(6)
    assert result['total'] == 4
    assert result['headcount'] == {'positive': 3, 'missing': 1}
    assert result['classes'] == {'S1': 1, 'S2': 1, 'S3': 1}
    assert next(x for x in result['coverage'] if x['field'] == 'okved_code')['present'] == 3
    assert next(x for x in result['coverage'] if x['field'] == 'annual_income')['present'] == 0
    assert not result['issue_types']


def test_suspicious_years_and_inn_duplicates(quality):
    svc, _, _ = quality
    rows = [dict(inn='1234567890', employee_count=10, employee_year=2027, annual_income=None, income_year=None,
                 region_code='ABC', okved_code='test'),
            dict(inn='1234567890', employee_count=0, employee_year=None, annual_income=None, income_year=None,
                 region_code='02', okved_code='46.90')]
    result = svc.summarize(rows, date(2026, 11, 10))
    issues = {item['label']: item['count'] for item in result['issue_types']}
    assert issues['Повтор ИНН в загрузке'] == 1
    assert issues['Отчетный год численности вне ожидаемого периода'] == 1
    assert issues['Несогласованные численность и отчетный год'] == 1
    assert result['suspicious_values'] == sum(issues.values())


def test_read_only_and_status(quality):
    svc, _, engine = quality
    with engine.connect() as conn:
        original = conn.execute(text('SELECT COUNT(*) FROM employer_observation')).scalar()
    svc.audit_batch(6)
    with engine.connect() as conn:
        assert conn.execute(text('SELECT COUNT(*) FROM employer_observation')).scalar() == original
    with pytest.raises(LookupError):
        svc.audit_batch(999)
    with pytest.raises(ValueError, match='завершенную'):
        svc.audit_batch(7)


def test_api(quality):
    _, api, _ = quality
    app = FastAPI(); app.include_router(api.router)
    client = TestClient(app)
    assert client.get('/api/data-quality/batches/6').status_code == 200
    assert client.get('/api/data-quality/batches/7').status_code == 400
    assert client.get('/api/data-quality/batches/999').status_code == 404


def test_empty_rows(quality):
    svc, _, _ = quality
    result = svc.summarize([], date(2026,11,10))
    assert result['total'] == 0
    assert all(c['share'] == 0 for c in result['coverage'])
    assert result['classes'] == {'S1':0,'S2':0,'S3':0}
