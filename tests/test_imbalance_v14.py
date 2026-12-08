"""V14 regression tests for train-fold-only undersampling and research metadata."""
import csv
from pathlib import Path
import numpy as np
from sklearn.linear_model import LogisticRegression
from test_headcount_prediction_v12 import svc

CSV = Path(__file__).resolve().parents[1] / 'data/fns/fns_extended_2026_11_10.csv'

def test_under_sampler_keeps_all_minority_and_caps_majority(svc):
    X = np.arange(100, dtype=float).reshape(-1, 1)
    y = np.array(['S1']*80 + ['S2']*15 + ['S3']*5)
    model = svc.MajorityUnderSampler(LogisticRegression(max_iter=500), ratio=2, random_state=42)
    model.fit(X, y)
    assert model.fit_class_counts_ == {'S1':40,'S2':15,'S3':5}
    assert len(model.predict(X[:3])) == 3

def test_undersample_reproducible_and_no_mutation(svc):
    X = np.arange(90).reshape(-1, 1)
    y = np.array(['S1']*70 + ['S2']*15 + ['S3']*5)
    old = y.copy()
    a = svc.MajorityUnderSampler(LogisticRegression(max_iter=500), ratio=2).fit(X, y)
    b = svc.MajorityUnderSampler(LogisticRegression(max_iter=500), ratio=2).fit(X, y)
    assert a.fit_class_counts_ == b.fit_class_counts_
    assert np.array_equal(a.predict(X), b.predict(X))
    assert np.array_equal(old, y)

def test_candidates_added_only_when_names_exist(svc):
    assert len(svc._candidates(has_names=False)) == 3
    assert len(svc._candidates(has_names=True)) == 7
    assert 'logreg_name_text_undersample' in svc._candidates(has_names=True)

def test_cv_diagnostics_and_no_leak(svc):
    with CSV.open(encoding='utf-8-sig', newline='') as handle:
        records = [(i+1, int(r['employee_count']) if r['employee_count'] else None,
                    r['region_code'], r['okved_code'], r['name'])
                   for i,r in enumerate(csv.DictReader(handle))]
    meta, data = svc.evaluate_records(records)
    assert meta['split']['train'] == 602 and meta['split']['test'] == 151
    assert len(meta['cv_candidates']) == 7
    assert all(0 <= c['cv_recall_s2_mean'] <= 1 for c in meta['cv_candidates'])
    assert all(0 <= c['cv_recall_s3_mean'] <= 1 for c in meta['cv_candidates'])
    assert not (set(meta['split']['train_observation_ids']) & set(meta['split']['test_observation_ids']))
    assert meta['protocol'] == 'headcount_band_supervised_v3'
    assert len(data) > 100
