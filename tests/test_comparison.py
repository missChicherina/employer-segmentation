"""Проверки API и реального SQL модуля сравнения подборок."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

from main import app
from services import comparison_service

client = TestClient(app)


@pytest.fixture
def db(monkeypatch):
    engine = create_engine('sqlite+pysqlite:///:memory:', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    monkeypatch.setattr(comparison_service, 'engine', engine)
    with engine.begin() as conn:
        for ddl in [
            'CREATE TABLE employer_selection(selection_id INTEGER PRIMARY KEY, batch_id INTEGER, run_id INTEGER, scenario TEXT, title TEXT, created_at TEXT)',
            'CREATE TABLE employer_selection_item(selection_id INTEGER, observation_id INTEGER, PRIMARY KEY(selection_id,observation_id))',
            'CREATE TABLE employer_observation(observation_id INTEGER PRIMARY KEY, batch_id INTEGER, employee_count INTEGER, region_code TEXT, okved_code TEXT)',
            'CREATE TABLE segment_result(observation_id INTEGER, run_id INTEGER, result_status TEXT, segment_code TEXT)',
        ]:
            conn.execute(text(ddl))
        conn.execute(text("INSERT INTO employer_selection VALUES (1,6,8,'B2B','Продажи',NULL),(2,6,8,'PAYROLL','Банк',NULL),(3,5,7,'ANALYTICS','Другой срез',NULL),(4,6,9,'ANALYTICS','Другой расчет',NULL),(5,6,8,'ANALYTICS','Пустая',NULL)"))
        conn.execute(text('INSERT INTO employer_observation VALUES (1,6,2,\'52\',\'46.12\'),(2,6,10,\'52\',NULL),(3,6,NULL,NULL,\'50.10\'),(4,6,0,\'77\',\'68.10\'),(5,5,100,\'77\',\'68.10\')'))
        conn.execute(text("INSERT INTO segment_result VALUES (1,8,'ASSIGNED','S1'),(2,8,'ASSIGNED','S1'),(3,8,'MISSING_DATA',NULL),(4,8,'NO_EMPLOYEES',NULL),(5,7,'ASSIGNED','S3')"))
        conn.execute(text('INSERT INTO employer_selection_item VALUES (1,1),(1,2),(1,3),(2,2),(2,4),(3,5)'))
    yield engine
    engine.dispose()


def test_endpoint_is_registered():
    assert '/api/comparison/selections' in app.openapi()['paths']


def test_sql_comparison_and_no_database_changes(db):
    before = None
    with db.connect() as conn:
        before = conn.execute(text('SELECT COUNT(*) FROM employer_selection_item')).scalar_one()
    resp = client.get('/api/comparison/selections?first_id=1&second_id=2')
    assert resp.status_code == 200, resp.text
    result = resp.json()
    assert result['intersection'] == 1
    assert result['union'] == 4
    assert result['jaccard_percent'] == 25.0
    assert result['first']['total'] == 3
    assert result['first']['known_employees'] == 12
    assert result['first']['with_positive_count'] == 2
    assert result['first']['average_positive'] == 6.0
    assert result['first']['missing_data'] == 1
    assert result['first']['with_okved'] == 2
    assert result['second']['no_employees'] == 1
    assert result['second']['known_employees'] == 10
    assert result['second']['segments']['S1'] == 1
    with db.connect() as conn:
        assert conn.execute(text('SELECT COUNT(*) FROM employer_selection_item')).scalar_one() == before


def test_reject_different_batches(db):
    resp = client.get('/api/comparison/selections?first_id=1&second_id=3')
    assert resp.status_code == 422
    assert 'одной загрузки' in resp.json()['detail']


def test_reject_different_runs(db):
    resp = client.get('/api/comparison/selections?first_id=1&second_id=4')
    assert resp.status_code == 422


def test_empty_set_comparison_has_null_jaccard(db):
    resp = client.get('/api/comparison/selections?first_id=5&second_id=2')
    assert resp.status_code == 200
    assert resp.json()['first']['average_positive'] is None
    assert resp.json()['first']['total'] == 0
    assert resp.json()['jaccard_percent'] == 0


def test_both_empty_returns_no_jaccard(db):
    with db.begin() as conn:
        conn.execute(text("INSERT INTO employer_selection VALUES (6,6,8,'B2B','Еще пустая',NULL)"))
    result = client.get('/api/comparison/selections?first_id=5&second_id=6').json()
    assert result['jaccard_percent'] is None
    assert result['union'] == 0


def test_same_selection_rejected(db):
    resp = client.get('/api/comparison/selections?first_id=1&second_id=1')
    assert resp.status_code == 422


def test_missing_selection_not_missing_route(db):
    resp = client.get('/api/comparison/selections?first_id=1&second_id=999')
    assert resp.status_code == 404
    assert resp.json()['detail'] == 'Подборка не найдена.'


def test_invalid_identifiers_do_not_hit_database():
    for query in ('first_id=-1&second_id=2', 'first_id=abc&second_id=2'):
        resp = client.get('/api/comparison/selections?'+query)
        assert resp.status_code == 422
