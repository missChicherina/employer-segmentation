"""Regression tests for training split, persisted inference, target batches and API."""
from datetime import date

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import CheckConstraint, create_engine, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from sqlalchemy.types import BigInteger

from main import app
from models import Base, ImportBatch, Employer, EmployerObservation, AnalysisRun, ClusterResult
from services import ml_experiment_service as service

@compiles(JSONB, "sqlite")
def _jsonb_sqlite(type_, compiler, **kw):
    return "JSON"

@compiles(BigInteger, "sqlite")
def _bigint_sqlite(type_, compiler, **kw):
    return "INTEGER"

@pytest.fixture
def db(monkeypatch):
    test_engine = create_engine("sqlite+pysqlite:///:memory:", poolclass=StaticPool,
                                connect_args={"check_same_thread": False})
    table = Base.metadata.tables['employer']
    for c in list(table.constraints):
        if isinstance(c, CheckConstraint) and c.name == 'ck_employer_inn':
            table.constraints.remove(c)
    Base.metadata.create_all(test_engine)
    monkeypatch.setattr(service, 'engine', test_engine)
    counts = [1]*20 + [2]*10 + [3]*15 + [5]*10 + [8]*10 + [14]*10 + [19]*7 + [32]*7 + [51]*6 + [80]*4 + [190]*2
    with Session(test_engine) as s, s.begin():
        for batch_id in (6, 7):
            s.add(ImportBatch(batch_id=batch_id, status='COMPLETED', source_name='test', snapshot_date=date(2026,11,10)))
        for i, count in enumerate(counts + [0, None], 1):
            s.add(Employer(employer_id=i, inn=str(i).zfill(10), name=f'Работодатель {i}'))
            for batch_id in (6, 7):
                s.add(EmployerObservation(observation_id=(batch_id-6)*1000+i, employer_id=i,
                    batch_id=batch_id, employee_count=count, employee_year=2025 if count is not None else None,
                    sme_category='MICRO', region_code='52', okved_code='46.1'))
    yield test_engine
    test_engine.dispose()


def test_split_and_metrics_do_not_use_test_to_fit():
    values = [1]*20 + [2]*10 + [3]*15 + [5]*10 + [8]*10 + [14]*10 + [19]*7 + [32]*7 + [51]*6 + [80]*4 + [190]*2
    labels, distances, p = service.evaluate_counts(values)
    assert len(p['train_observation_ids']) + len(p['test_observation_ids']) == len(values)
    assert not set(p['train_observation_ids']) & set(p['test_observation_ids'])
    assert len(p['test_observation_ids']) == 21
    assert abs(p['scaler_mean'][0] - np.log1p(np.array(values)[p['train_observation_ids']]).mean()) < 1e-12
    assert p['train_metrics']['n'] + p['test_metrics']['n'] == len(values)
    assert len(p['k_comparison']) == 5
    assert p['centers_employee_count_approx'] == sorted(p['centers_employee_count_approx'])
    replay, replay_dist = service._predict(values, p)
    assert replay == labels
    np.testing.assert_allclose(replay_dist, distances)


def test_repeatable_and_rejects_bad_input():
    counts = list(range(1, 48))
    one = service.evaluate_counts(counts)
    two = service.evaluate_counts(counts)
    assert one[0] == two[0]
    assert one[2]['train_observation_ids'] == two[2]['train_observation_ids']
    with pytest.raises(ValueError): service.evaluate_counts([1]*30)
    with pytest.raises(ValueError): service.evaluate_counts([1, 2, 3])
    with pytest.raises(ValueError): service._predict([0], one[2])


def test_db_saved_run_and_predict_without_retraining(db, monkeypatch):
    response = service.run_experiment(6)
    assert response['included'] == 101
    assert sum((response['excluded']['zero_headcount'], response['excluded']['missing_headcount'])) == 2
    run = response['run_id']
    stored = service.read_experiment(run)
    assert stored['train']['n'] + stored['test']['n'] == 101
    with Session(db) as s:
        assert len(s.scalars(select(ClusterResult).where(ClusterResult.run_id == run)).all()) == 101
        params = s.get(AnalysisRun,run).parameters_json
        assert params['experiment_protocol'] == 'holdout_80_20_v1'
    prediction = service.predict_counts(run, [1, 7, 150])
    assert prediction['count'] == 3
    target = service.predict_target_batch(run, 7)
    assert target['included'] == 101
    assert sum(target['cluster_counts'].values()) == 101
    assert target['first_20'][0]['cluster'] == prediction['results'][0]['cluster']
    with pytest.raises(ValueError): service.predict_target_batch(run, 6)
    with pytest.raises(LookupError): service.read_experiment(999)
    with pytest.raises(LookupError): service.predict_counts(999,[1])


def test_http_routes(db):
    paths = app.openapi()['paths']
    assert '/api/batches/{batch_id}/ml-experiment' in paths
    assert '/api/ml-experiments/{run_id}/predict' in paths
    client = TestClient(app)
    response = client.post('/api/batches/6/ml-experiment')
    assert response.status_code == 200, response.text
    run = response.json()['run_id']
    assert client.get(f'/api/ml-experiments/{run}').status_code == 200
    assert client.post(f'/api/ml-experiments/{run}/predict',json={'counts':[1,5,30]}).status_code == 200
    assert client.get(f'/api/ml-experiments/{run}/target-batches/7').status_code == 200
    assert client.get(f'/api/ml-experiments/{run}/target-batches/6').status_code == 400
    assert client.post(f'/api/ml-experiments/{run}/predict',json={'counts':[0]}).status_code == 400
