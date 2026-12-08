"""Robustness diagnostics: five paired splits, fold-local preprocessing, persisted run."""
import csv
import io
from pathlib import Path
import joblib
import pytest
from test_headcount_prediction_v12 import svc

DATA = Path(__file__).resolve().parents[1] / 'data/fns/fns_extended_2026_11_10.csv'


def records():
    rows = list(csv.DictReader(io.StringIO(DATA.read_text(encoding='utf-8-sig'))))
    return [(i + 1, int(r['employee_count']) if r['employee_count'] else None,
             r['region_code'], r['okved_code'], r['name']) for i, r in enumerate(rows)]


def test_repeated_holdout_on_fns_data(svc):
    from services import headcount_stability_service as stability
    meta, data = stability.evaluate_stability(records())
    assert meta['protocol'] == stability.PROTOCOL
    assert meta['eligible_count'] == 753
    assert len(meta['per_split']) == 15
    assert len(meta['summary']) == 3
    assert meta['seeds'] == list(stability.SEEDS)
    assert all(x['train_n'] == 602 and x['test_n'] == 151 for x in meta['per_split'])
    assert all(0 <= x['recall_s2'] <= 1 and 0 <= x['recall_s3'] <= 1 for x in meta['per_split'])
    assert len(meta['paired_comparison']) == 5
    assert set(meta['models']) == {'dummy', 'random_forest', 'logreg_name_text'}
    saved = joblib.load(io.BytesIO(data))
    assert saved['seed'] == 42
    assert saved['model'].predict([svc._features('02', '56.10', 'ООО Тест')]).shape == (1,)


def test_bad_data_rejected(svc):
    from services import headcount_stability_service as stability
    with pytest.raises(ValueError, match='название'):
        stability.evaluate_stability([(i, 1, '02', '56.10', '') for i in range(30)])
    with pytest.raises(ValueError, match='Повторяющиеся'):
        stability.evaluate_stability([(1, 1, '02', '56.10', 'ООО X')]*30)


def test_routes(svc):
    from api.headcount_stability import router
    assert {r.path for r in router.routes} == {
        '/api/batches/{batch_id}/headcount-stability',
        '/api/headcount-stability/{run_id}',
    }


def test_stability_sqlite_persistence(svc, monkeypatch):
    from services import headcount_stability_service as stability
    from sqlalchemy import create_engine, text
    engine = create_engine('sqlite+pysqlite:///:memory:')
    with engine.begin() as c:
        c.execute(text('CREATE TABLE import_batch (batch_id BIGINT PRIMARY KEY, source_name TEXT NOT NULL, imported_at TEXT, status TEXT NOT NULL, snapshot_date DATE NOT NULL)'))
        c.execute(text('CREATE TABLE employer (employer_id BIGINT PRIMARY KEY, inn TEXT NOT NULL, name TEXT NOT NULL)'))
        c.execute(text('CREATE TABLE employer_observation (observation_id BIGINT PRIMARY KEY, employer_id BIGINT NOT NULL, batch_id BIGINT NOT NULL, sme_category TEXT NOT NULL, employee_count INTEGER, employee_year INTEGER, okved_code TEXT, region_code TEXT, registration_date DATE, annual_income NUMERIC, income_year INTEGER)'))
        c.execute(text('CREATE TABLE ml_classifier_run (run_id INTEGER PRIMARY KEY AUTOINCREMENT, batch_id BIGINT NOT NULL, parameters_json TEXT NOT NULL, model_data BLOB NOT NULL, created_at TIMESTAMP NOT NULL)'))
        c.execute(text("INSERT INTO import_batch (batch_id, source_name, status, snapshot_date) VALUES (6, 'test.csv', 'COMPLETED', '2026-11-10')"))
        rs = records()
        c.execute(text('INSERT INTO employer (employer_id, inn, name) VALUES (:id,:inn,:name)'),
                  [dict(id=i, inn=str(i).zfill(10), name=str(name)) for i, _, _, _, name in rs])
        c.execute(text("INSERT INTO employer_observation (observation_id,employer_id,batch_id,sme_category,employee_count,employee_year,region_code,okved_code) VALUES (:id,:id,6,'MICRO',:n,2025,:r,:o)"),
                  [dict(id=i,n=n,r=r,o=o) for i,n,r,o,_ in rs])
    monkeypatch.setattr(stability, 'engine', engine)
    saved = stability.run_stability(6)
    assert saved['run_id'] > 0
    loaded = stability.read_stability(saved['run_id'])
    assert loaded['summary'] == saved['summary']
    with pytest.raises(LookupError):
        stability.read_stability(9999)
