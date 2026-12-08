"""V26 enriched source audit, strict parsing and SQLite persistence."""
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
def env(monkeypatch):
    db = types.ModuleType('database')
    db.engine = create_engine('sqlite+pysqlite:///:memory:', poolclass=StaticPool,
                              connect_args={'check_same_thread': False})
    monkeypatch.syspath_prepend(str(ROOT))
    monkeypatch.setitem(sys.modules, 'database', db)
    names = ('services.enrichment_service', 'api.enrichment')
    for n in names:
        sys.modules.pop(n, None)
    with db.engine.begin() as c:
        c.execute(text('CREATE TABLE import_batch (batch_id INTEGER PRIMARY KEY,source_name TEXT,snapshot_date DATE,status TEXT,imported_at TIMESTAMP)'))
        c.execute(text('CREATE TABLE employer (employer_id INTEGER PRIMARY KEY,inn TEXT,name TEXT,ogrn TEXT)'))
        c.execute(text('CREATE TABLE employer_observation (observation_id INTEGER PRIMARY KEY,employer_id INTEGER,batch_id INTEGER,sme_category TEXT,employee_count INTEGER,employee_year INTEGER,okved_code TEXT,region_code TEXT,registration_date DATE,annual_income NUMERIC,income_year INTEGER)'))
        c.execute(text("INSERT INTO import_batch (batch_id,source_name,snapshot_date,status) VALUES (6,'fns','2026-11-10','COMPLETED'),(7,'bad','2026-11-10','FAILED')"))
        c.execute(text("INSERT INTO employer VALUES (1,'1234567890','Альфа',NULL),(2,'0987654321','Бета',NULL)"))
        c.execute(text("INSERT INTO employer_observation (observation_id,employer_id,batch_id,sme_category) VALUES (1,1,6,'MICRO'),(2,2,7,'MICRO')"))
    svc = importlib.import_module('services.enrichment_service')
    svc.metadata.reflect(bind=db.engine, only=['import_batch','employer'])
    svc.metadata.create_all(bind=db.engine)
    api = importlib.import_module('api.enrichment')
    yield svc, api, db.engine
    for n in names:
        sys.modules.pop(n, None)
    db.engine.dispose()


def sample_csv():
    return 'inn;registration_date;annual_income;income_year\n1234567890;2016-04-10;1250000.50;2025\n1111111111;2018-05-10;;\n'.encode('utf-8')


def params(content=None, **kwargs):
    return {**dict(batch_id=6, source_code='GIR_BO', source_title='Отчетность 2025',
        source_snapshot_date=date(2026, 9, 15), filename='income.csv',
        content=sample_csv() if content is None else content, dry_run=True), **kwargs}


def test_parser_fails_closed(env):
    svc, _, _ = env
    for csv_text in [
        'inn;registration_date\n1234567890;\n',
        'inn;registration_date\n1234567890;2025-01-01\n1234567890;2025-01-01\n',
        'inn;annual_income;income_year\n1234567890;22.14;\n',
        'inn;annual_income;income_year\n1234567890;NaN;2025\n',
        'inn;registration_date\n1234567890;2026-50-31\n',
        'inn;illegal_column\n1234567890;test\n',
    ]:
        with pytest.raises(ValueError):
            svc.parse_csv(csv_text.encode())
    assert len(svc.parse_csv(sample_csv())) == 2


def test_preview_then_save_and_idempotence(env):
    svc, _, engine = env
    preview = svc.process_csv(**params())
    assert preview['matched'] == 1 and preview['unmatched'] == 1
    assert preview['saved'] is False
    with engine.connect() as c:
        assert c.execute(text('SELECT COUNT(*) FROM enrichment_import')).scalar() == 0
    result = svc.process_csv(**params(dry_run=False))
    assert result['saved'] is True and result['import_id'] >= 1
    with engine.connect() as c:
        assert c.execute(text('SELECT COUNT(*) FROM enrichment_record')).scalar() == 1
        assert c.execute(text('SELECT annual_income FROM employer_observation WHERE observation_id=1')).scalar() is None
    with pytest.raises(ValueError, match='уже был'):
        svc.process_csv(**params(dry_run=False))
    assert svc.list_enrichment_imports(6)['imports'][0]['matched'] == 1


def test_not_allowed_to_infer_match_from_other_batch(env):
    svc, _, _ = env
    unmatched = b'inn,registration_date\n0987654321,2020-01-01\n'
    with pytest.raises(ValueError, match='Ни один ИНН'):
        svc.process_csv(**params(content=unmatched))
    with pytest.raises(ValueError, match='завершенную'):
        svc.process_csv(**params(batch_id=7))


def test_late_source_is_flagged(env):
    svc, _, _ = env
    result = svc.process_csv(**params(source_snapshot_date=date(2026,11,20)))
    assert result['eligible_by_source_date'] is False


def test_api_preview_and_save(env):
    _, api, _ = env
    app = FastAPI(); app.include_router(api.router)
    client = TestClient(app)
    form = dict(batch_id='6', source_code='EGRUL', source_title='Сведения ЕГРЮЛ',
                source_snapshot_date='2026-09-15', dry_run='true')
    files = {'file': ('new.csv', sample_csv(), 'text/csv')}
    response = client.post('/api/enrichment/csv', data=form, files=files)
    assert response.status_code == 200, response.text
    assert response.json()['matched'] == 1
    assert response.json()['saved'] is False
    response = client.post('/api/enrichment/csv', data={**form,'dry_run':'false'}, files=files)
    assert response.status_code == 200, response.text
    assert response.json()['saved'] is True
    assert len(client.get('/api/enrichment/batches/6').json()['imports']) == 1
    assert client.post('/api/enrichment/csv', data={**form,'dry_run':'false'}, files=files).status_code == 422


def test_no_extra_source_fields(env):
    svc, _, _ = env
    with pytest.raises(ValueError, match='Заголовок'):
        svc.parse_csv(b'inn,employee_count\n1234567890,100\n')
    with pytest.raises(ValueError, match='Некорректная'):
        svc.process_csv(**params(source_code='UNKNOWN'))
