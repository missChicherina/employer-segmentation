"""Контракт и интеграционная проверка SQL для модуля зарплатных проектов."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

from main import app
from services import payroll_service

client = TestClient(app)


@pytest.fixture
def db(monkeypatch):
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    monkeypatch.setattr(payroll_service, "engine", engine)
    with engine.begin() as conn:
        statements = [
            "CREATE TABLE employer_selection(selection_id INTEGER PRIMARY KEY, batch_id INTEGER, run_id INTEGER, scenario TEXT, title TEXT, created_at TEXT)",
            "CREATE TABLE employer_selection_item(selection_id INTEGER, observation_id INTEGER, PRIMARY KEY(selection_id, observation_id))",
            "CREATE TABLE employer(employer_id INTEGER PRIMARY KEY, inn TEXT, name TEXT)",
            "CREATE TABLE employer_observation(observation_id INTEGER PRIMARY KEY, employer_id INTEGER, batch_id INTEGER, employee_count INTEGER, sme_category TEXT, region_code TEXT, okved_code TEXT)",
            "CREATE TABLE segment_result(observation_id INTEGER, run_id INTEGER, result_status TEXT, segment_code TEXT)",
        ]
        for statement in statements:
            conn.execute(text(statement))
        conn.execute(text("INSERT INTO employer_selection VALUES (1,6,8,'PAYROLL','Test',NULL),(2,6,8,'B2B','Other',NULL)"))
        conn.execute(text("INSERT INTO employer VALUES (1,'0229951687','Альтернатива'),(2,'7700000001','Фирма 2'),(3,'7700000002','Нет работников'),(4,'7700000003','Нет данных'),(5,'7700000004','Другой срез'),(6,'7700000005','Средняя')"))
        conn.execute(text("""INSERT INTO employer_observation VALUES
            (1,1,6,1,'MICRO','02','56.10'),
            (2,2,6,10,'MICRO','52','46.12'),
            (3,3,6,0,'MICRO','52','46.20'),
            (4,4,6,NULL,'MICRO','52',NULL),
            (5,5,5,30,'SMALL','52','46.20'),
            (6,6,6,26,'SMALL','52','46.20')"""))
        conn.execute(text("""INSERT INTO segment_result VALUES
            (1,8,'ASSIGNED','S1'),(2,8,'ASSIGNED','S1'),
            (3,8,'NO_EMPLOYEES',NULL),(4,8,'MISSING_DATA',NULL),
            (5,8,'ASSIGNED','S2'),(6,8,'ASSIGNED','S2')"""))
    yield engine
    engine.dispose()


def request(selection_id=1, **fields):
    return client.post(f"/api/selections/{selection_id}/payroll-target", json=fields)


def test_route_registered():
    assert "/api/selections/{selection_id}/payroll-target" in app.openapi()["paths"]


def test_s1_known_sum_and_preview_without_side_effects(db):
    response = request(segment="S1")
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["matched"] == 2
    assert result["known_employees"] == 11
    assert result["with_positive_count"] == 2
    assert result["no_employees"] == 0
    assert result["missing_data"] == 0
    assert result["added"] == 0
    with db.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM employer_selection_item")).scalar_one() == 0


def test_no_employees_not_added_to_known_sum(db):
    result = request(segment="NO_EMPLOYEES").json()
    assert result["matched"] == 1
    assert result["no_employees"] == 1
    assert result["known_employees"] == 0
    assert result["with_positive_count"] == 0


def test_missing_data_not_treated_as_zero_employees(db):
    result = request(segment="MISSING_DATA").json()
    assert result["matched"] == 1
    assert result["missing_data"] == 1
    assert result["no_employees"] == 0
    assert result["known_employees"] == 0


def test_region_category_okved_and_employee_bounds(db):
    result = request(category="MICRO", region_code="52", okved_class="46",
                     min_employees=5, max_employees=15).json()
    assert result["matched"] == 1
    assert result["known_employees"] == 10
    assert result["examples"][0]["inn"] == "7700000001"


def test_save_twice_and_isolation(db):
    first = request(segment="S1", preview=False)
    assert first.status_code == 200, first.text
    assert first.json()["added"] == 2
    second = request(segment="S1", preview=False)
    assert second.status_code == 200, second.text
    assert second.json()["added"] == 0
    assert second.json()["already_selected"] == 2
    with db.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM employer_selection_item")).scalar_one() == 2


def test_wrong_scenario(db):
    response = request(2, segment="S1")
    assert response.status_code == 422
    assert "Зарплатные проекты" in response.json()["detail"]


def test_not_found_is_real_error(db):
    response = request(999, segment="S1")
    assert response.status_code == 404
    assert response.json()["detail"] == "Подборка не найдена."


def test_all_filters_blank_rejected(db):
    response = request()
    assert response.status_code == 422


def test_bad_range_rejected(db):
    response = request(min_employees=20, max_employees=5)
    assert response.status_code == 422


def test_negative_count_rejected():
    response = request(min_employees=-1)
    assert response.status_code == 422


def test_unset_okved_filter(db):
    result = request(okved_class="Не указан").json()
    assert result["matched"] == 1
    assert result["missing_data"] == 1


def test_run_not_leaking_to_other_batch(db):
    result = request(segment="S2").json()
    assert result["matched"] == 1
    assert result["known_employees"] == 26
