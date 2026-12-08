"""Проверки B2B API и SQL на настоящем SQLite без подмены SQL-операций."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool
from main import app
from services import b2b_service

client = TestClient(app)


@pytest.fixture
def database(monkeypatch):
    engine = create_engine('sqlite+pysqlite:///:memory:', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    monkeypatch.setattr(b2b_service, 'engine', engine)
    with engine.begin() as conn:
        for sql in [
            'CREATE TABLE employer_selection(selection_id INTEGER PRIMARY KEY, batch_id INTEGER, run_id INTEGER, scenario TEXT, title TEXT, created_at TEXT)',
            'CREATE TABLE employer_selection_item(selection_id INTEGER, observation_id INTEGER, PRIMARY KEY(selection_id, observation_id))',
            'CREATE TABLE employer(employer_id INTEGER PRIMARY KEY, inn TEXT, name TEXT)',
            'CREATE TABLE employer_observation(observation_id INTEGER PRIMARY KEY, employer_id INTEGER, batch_id INTEGER, employee_count INTEGER, sme_category TEXT, region_code TEXT, okved_code TEXT)',
            'CREATE TABLE segment_result(observation_id INTEGER, run_id INTEGER, result_status TEXT, segment_code TEXT)',
        ]:
            conn.execute(text(sql))
        conn.execute(text("INSERT INTO employer_selection VALUES (1,6,8,'B2B','Тест',NULL),(2,6,8,'PAYROLL','Другое',NULL)"))
        conn.execute(text("INSERT INTO employer VALUES (1,'0229951687','Альтернатива'),(2,'7700000001','Ромашка'),(3,'7700000002','Другой срез'),(4,'7700000003','Малое предприятие'),(5,'7700000004','Неизвестно')"))
        conn.execute(text("""INSERT INTO employer_observation VALUES
            (1,1,6,1,'MICRO','02','56.10'),
            (2,2,6,10,'MICRO','52','46.12'),
            (3,3,5,11,'MICRO','52','46.20'),
            (4,4,6,26,'SMALL','52','46.19'),
            (5,5,6,NULL,'MICRO','52',NULL)"""))
        conn.execute(text("""INSERT INTO segment_result VALUES
            (1,8,'ASSIGNED','S1'),(2,8,'ASSIGNED','S1'),
            (3,8,'ASSIGNED','S1'),(4,8,'ASSIGNED','S2'),
            (5,8,'MISSING_DATA',NULL)"""))
    yield engine
    engine.dispose()


def test_openapi_route():
    assert '/api/selections/{selection_id}/b2b-target' in app.openapi()['paths']


def test_filter_combination_and_batch_isolation(database):
    result = client.post('/api/selections/1/b2b-target', json={
        'segment':'S1','category':'MICRO','region_code':'52','okved_class':'46',
        'min_employees':5,'max_employees':15,'preview':True,
    })
    assert result.status_code == 200, result.text
    data = result.json()
    assert data['matched'] == 1
    assert data['added'] == 0
    assert [x['inn'] for x in data['examples']] == ['7700000001']
    with database.connect() as conn:
        assert conn.execute(text('SELECT COUNT(*) FROM employer_selection_item')).scalar_one() == 0


def test_add_and_repeat_no_duplicates(database):
    payload={'segment':'S1','preview':False}
    first=client.post('/api/selections/1/b2b-target',json=payload)
    assert first.status_code==200,first.text
    assert first.json()['matched']==2
    assert first.json()['added']==2
    second=client.post('/api/selections/1/b2b-target',json=payload)
    assert second.status_code==200,second.text
    assert second.json()['already_selected']==2
    assert second.json()['added']==0
    with database.connect() as conn:
        assert conn.execute(text('SELECT COUNT(*) FROM employer_selection_item')).scalar_one()==2


def test_scenario_is_restricted(database):
    response=client.post('/api/selections/2/b2b-target',json={'segment':'S1'})
    assert response.status_code==422
    assert 'B2B' in response.json()['detail']


def test_invalid_bounds(database):
    response=client.post('/api/selections/1/b2b-target',json={'min_employees':30,'max_employees':10})
    assert response.status_code==422
    assert 'превышает' in response.json()['detail']


def test_empty_filter_rejected(database):
    response=client.post('/api/selections/1/b2b-target',json={})
    assert response.status_code==422


def test_null_filters_work(database):
    response=client.post('/api/selections/1/b2b-target',json={'segment':'S1'})
    assert response.status_code==200
    assert response.json()['matched']==2


def test_missing_values_filter(database):
    response=client.post('/api/selections/1/b2b-target',json={'okved_class':'Не указан'})
    assert response.status_code==200
    assert response.json()['matched']==1


def test_unknown_selection_is_not_missing_route(database):
    response=client.post('/api/selections/999/b2b-target',json={'segment':'S1'})
    assert response.status_code==404
    assert response.json()['detail']=='Подборка не найдена.'


def test_invalid_region(database):
    response=client.post('/api/selections/1/b2b-target',json={'region_code':'XYZ'})
    assert response.status_code==422


def test_negative_bound_rejected_by_pydantic():
    response=client.post('/api/selections/1/b2b-target',json={'min_employees':-3})
    assert response.status_code==422
