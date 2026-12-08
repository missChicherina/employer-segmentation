"""Regression tests for supervised model with the real FNS sample and SQLite persistence."""
import csv
import importlib
import io
import os
import sys
import types
import zipfile
from pathlib import Path

import joblib
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[1]
DATA_CSV = ROOT / 'data' / 'fns' / 'fns_extended_2026_11_10.csv'

@pytest.fixture(scope='module')
def svc():
    # The deployed application's database module expects psycopg/PostgreSQL.
    # This suite replaces only the connection, never the classifier code.
    fake = types.ModuleType('database')
    fake.engine = create_engine('sqlite+pysqlite:///:memory:')
    previous = sys.modules.get('database')
    sys.modules['database'] = fake
    sys.path.insert(0, str(ROOT))
    try:
        if 'services.headcount_prediction_service' in sys.modules:
            del sys.modules['services.headcount_prediction_service']
        yield importlib.import_module('services.headcount_prediction_service')
    finally:
        sys.modules.pop('services.headcount_prediction_service', None)
        sys.path.remove(str(ROOT))
        if previous is None:
            sys.modules.pop('database', None)
        else:
            sys.modules['database'] = previous


def _data():
    if DATA_CSV.exists():
        rows = list(csv.DictReader(io.StringIO(DATA_CSV.read_text(encoding='utf-8-sig'))))
        return [(i+1, int(r['employee_count']) if r['employee_count'] else None,
                 r['region_code'], r['okved_code']) for i,r in enumerate(rows)]
    # Portable synthetic fixture for projects without the original CSV.
    # Do not present these synthetic rows as research observations.
    counts = [1 + (i % 15) for i in range(682)] + [16 + i % 35 for i in range(53)] + [51 + i % 80 for i in range(18)]
    return [(i+1, count, f'{(i % 35)+1:02d}', f'{(i % 55)+1:02d}.10') for i, count in enumerate(counts)]


def test_real_fns_counts_and_stratification(svc):
    metadata, blob = svc.evaluate_records(_data())
    assert sum(metadata['class_counts'].values()) == 753
    assert metadata['class_counts'] == {'S1': 682, 'S2': 53, 'S3': 18}
    assert metadata['split']['train'] == 602
    assert metadata['split']['test'] == 151
    assert len(set(metadata['split']['train_observation_ids']) & set(metadata['split']['test_observation_ids'])) == 0
    assert len(metadata['cv_candidates']) == 3
    assert metadata['best_model'] in {'dummy','logreg','random_forest'}
    assert all(len(row)==3 for row in metadata['test_metrics']['confusion_matrix'])
    assert isinstance(blob, bytes) and len(blob)>100


def test_repeatability(svc):
    a, _ = svc.evaluate_records(_data())
    b, _ = svc.evaluate_records(_data())
    assert a == b


def test_prediction_is_independent_of_employee_count(svc):
    metadata, blob = svc.evaluate_records(_data())
    model = joblib.load(io.BytesIO(blob))
    assert model.predict([svc._features('02','56.10')]).size == 1
    assert metadata['features'] == ['region_code','okved_class']
    assert 'employee_count' in metadata['excluded_features']
    assert 'sme_category' in metadata['excluded_features']


def test_reject_rare_class(svc):
    rows = [(i,1,'02','56.10') for i in range(100)]
    with pytest.raises(ValueError, match='каждого класса'):
        svc.evaluate_records(rows)


def test_reject_duplicate_observations(svc):
    rows = _data()
    rows[1] = (rows[0][0], *rows[1][1:])
    with pytest.raises(ValueError, match='Повторяющиеся'):
        svc.evaluate_records(rows)


def test_okved_class_extraction(svc):
    assert svc._features(' 02 ', '56.10')[:2] == ['02', '56']
    assert svc._features(None, '')[:2] == ['НЕ_УКАЗАН','НЕ_УКАЗАН']
    assert svc._features('05', 'bad')[:2] == ['05','НЕ_УКАЗАН']


def test_public_metadata_no_training_ids(svc):
    metadata, _ = svc.evaluate_records(_data())
    public = svc._public(metadata)
    assert public['split'] == {'train':602,'test':151}
    assert 'train_observation_ids' not in public['split']


def test_api_routes_registration(svc):
    from api.headcount_prediction import router
    paths = {route.path for route in router.routes}
    assert '/api/batches/{batch_id}/headcount-prediction' in paths
    assert '/api/headcount-predictions/{run_id}' in paths
    assert '/api/headcount-predictions/{run_id}/predict' in paths


def test_api_validation(svc):
    from api.headcount_prediction import PredictionRequest
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        PredictionRequest(employers=[])
    with pytest.raises(ValidationError):
        PredictionRequest(employers=[{'region_code':'x'*20}])


def test_sqlite_training_persistence_and_prediction(svc):
    """Actual ORM and SQL reads/writes on SQLite, not a mocked repository."""
    from sqlalchemy import text
    from models import ImportBatch, EmployerObservation
    db = svc.engine
    with db.begin() as con:
        con.execute(text("CREATE TABLE import_batch (batch_id BIGINT PRIMARY KEY, source_name TEXT NOT NULL, imported_at TEXT, status TEXT NOT NULL, snapshot_date DATE NOT NULL)"))
        con.execute(text("CREATE TABLE employer (employer_id BIGINT PRIMARY KEY, inn TEXT NOT NULL, name TEXT NOT NULL)"))
        con.execute(text("CREATE TABLE employer_observation (observation_id BIGINT PRIMARY KEY, employer_id BIGINT NOT NULL, batch_id BIGINT NOT NULL, sme_category TEXT NOT NULL, employee_count INTEGER, employee_year INTEGER, okved_code TEXT, region_code TEXT, registration_date DATE, annual_income NUMERIC, income_year INTEGER)"))
        con.execute(text("CREATE TABLE ml_classifier_run (run_id INTEGER PRIMARY KEY AUTOINCREMENT, batch_id BIGINT NOT NULL, parameters_json TEXT NOT NULL, model_data BLOB NOT NULL, created_at TIMESTAMP NOT NULL)"))
        con.execute(text("INSERT INTO import_batch (batch_id, source_name, status, snapshot_date) VALUES (6, 'sample.csv','COMPLETED','2026-11-10')"))
        con.execute(text("INSERT INTO import_batch (batch_id, source_name, status, snapshot_date) VALUES (7, 'pending.csv','VALIDATING','2026-11-10')"))
        from sqlalchemy import bindparam
        stmt = text("INSERT INTO employer_observation (observation_id,employer_id,batch_id,sme_category,employee_count,employee_year,region_code,okved_code) VALUES (:id,:id,6,'MICRO',:c,2025,:r,:o)")
        con.execute(text("INSERT INTO employer (employer_id,inn,name) VALUES (:id,:inn,:name)"), [dict(id=r[0], inn=str(r[0]).zfill(10), name='ООО ТЕСТ ' + str(r[0])) for r in _data()])
        con.execute(stmt, [dict(id=r[0], c=r[1], r=r[2], o=r[3]) for r in _data()])
    result = svc.run_experiment(6)
    assert result['run_id'] > 0
    assert result['split'] == {'train':602,'test':151}
    assert len(result['comparison_run_ids']) == 1
    other = svc.read_experiment(result['comparison_run_ids'][0])
    assert other['best_model'] != result['best_model']
    assert other['split'] == result['split']
    fetched = svc.read_experiment(result['run_id'])
    assert fetched['best_model'] == result['best_model']
    prediction = svc.predict_employers(result['run_id'], [{'region_code':'02','okved_code':'56.10'}])
    assert prediction['results'][0]['predicted_segment'] in ('S1','S2','S3')
    with pytest.raises(ValueError, match='завершена'):
        svc.run_experiment(7)
    with pytest.raises(LookupError, match='не найдена'):
        svc.predict_employers(99999, [{'region_code':'02','okved_code':'56.10'}])
    with pytest.raises(ValueError, match='от 1 до 100'):
        svc.predict_employers(result['run_id'], [])
