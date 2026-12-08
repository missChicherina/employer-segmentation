"""K-means ФНС: признаки, воспроизводимость, транзакции и HTTP-контракт."""
from datetime import date

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, CheckConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.pool import StaticPool
from sqlalchemy.types import BigInteger

import clustering
from main import app
from models import Base, ImportBatch, EmployerObservation, AnalysisRun, ClusterResult, Employer
from services import results_service
from sqlalchemy.orm import Session


@compiles(JSONB, "sqlite")
def _jsonb_sqlite(type_, compiler, **kw):
    return "JSON"


@compiles(BigInteger, "sqlite")
def _bigint_sqlite(type_, compiler, **kw):
    return "INTEGER"


@pytest.fixture
def db(monkeypatch):
    engine = create_engine("sqlite+pysqlite:///:memory:",
                           poolclass=StaticPool,
                           connect_args={"check_same_thread": False})
    # PostgreSQL regex CHECK несовместим с синтаксисом SQLite.
    employer_table = Base.metadata.tables["employer"]
    for constraint in list(employer_table.constraints):
        if isinstance(constraint, CheckConstraint) and constraint.name == "ck_employer_inn":
            employer_table.constraints.remove(constraint)
    Base.metadata.create_all(engine)
    monkeypatch.setattr(clustering, "engine", engine)
    monkeypatch.setattr(results_service, "engine", engine)
    with Session(engine) as session, session.begin():
        session.add(ImportBatch(batch_id=6, source_name="fns.csv",
                                snapshot_date=date(2026, 11, 10), status="COMPLETED"))
        counts = [1, 1, 2, 4, 7, 16, 24, 48, 51, 70, 204, 0, None]
        for i, count in enumerate(counts, start=1):
            session.add(Employer(employer_id=i, inn=str(i).zfill(10), name=f"Работодатель {i}"))
            session.add(EmployerObservation(
                observation_id=i, employer_id=i, batch_id=6,
                sme_category="MICRO", employee_count=count,
                employee_year=2025 if count is not None else None,
                registration_date=None, region_code="52", okved_code="46.90"
            ))
    yield engine
    engine.dispose()


def test_model_accepts_only_one_numeric_feature():
    labels, distances, params = clustering.fit_headcount_kmeans([1, 2, 3, 30, 50, 200])
    assert params["features"] == ["employee_count"]
    assert params["headcount_transform"] == "log1p"
    assert len(labels) == len(distances) == 6
    assert set(labels) == {0, 1, 2}
    assert all(x >= 0 for x in distances)
    assert params["centers_employee_count_approx"] == sorted(params["centers_employee_count_approx"])


def test_determinism():
    values = [1, 1, 2, 3, 5, 7, 16, 20, 40, 51, 80, 200]
    one = clustering.fit_headcount_kmeans(values)
    two = clustering.fit_headcount_kmeans(values)
    np.testing.assert_array_equal(one[0], two[0])
    np.testing.assert_allclose(one[1], two[1])
    assert one[2]["centers_scaled"] == two[2]["centers_scaled"]


@pytest.mark.parametrize("values", [[1, 2], [1, 1, 1, 2, 2], [1, 2, 0], [1, -2, 10], [1, 2, float("nan")]])
def test_invalid_training_values(values):
    with pytest.raises(ValueError):
        clustering.fit_headcount_kmeans(values)


def test_real_database_flow_and_old_results(db):
    response = clustering.run_clustering_by_batch_id(6)
    assert response["status"] == "COMPLETED"
    assert response["total"] == 13
    assert response["included"] == 11
    assert response["excluded"] == {"missing_headcount": 1, "zero_headcount": 1}
    assert sum(response["cluster_counts"].values()) == 11
    with Session(db) as session:
        run = session.get(AnalysisRun, response["run_id"])
        assert run.method == "KMEANS"
        assert run.parameters_json["features"] == ["employee_count"]
        assert len(session.scalars(select(ClusterResult).where(ClusterResult.run_id == run.run_id)).all()) == 11
        assert session.scalars(select(EmployerObservation).where(EmployerObservation.batch_id == 6)).all()[0].registration_date is None
    result = results_service.read_clustering_results(response["run_id"])
    assert result["total_clustered"] == 11
    assert result["features"] == ["employee_count"]
    assert all(x["organization_age_years"] is None for x in result["results"])
    assert result["centers_employee_count_approx"] == sorted(result["centers_employee_count_approx"])


def test_http_registration_and_real_response(db):
    assert "/api/batches/{batch_id}/cluster" in app.openapi()["paths"]
    client = TestClient(app)
    r = client.post("/api/batches/6/cluster")
    assert r.status_code == 200, r.text
    r2 = client.get(f"/api/runs/{r.json()['run_id']}/clusters")
    assert r2.status_code == 200
    assert r2.json()["total_clustered"] == 11


def test_invalid_batch_does_not_insert_run(db):
    with pytest.raises(LookupError):
        clustering.run_clustering_by_batch_id(100500)
    with Session(db) as session:
        assert session.scalars(select(AnalysisRun)).all() == []


def test_legacy_age_calculation_unchanged():
    assert clustering.calculate_age(date(2020, 12, 1), date(2026, 11, 10)) == 5
