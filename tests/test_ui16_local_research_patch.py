"""UI-16 loads a local FNS panel, never approves research CSV for ML."""
import csv
import json
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from services.fns_local_transition_readiness import local_transition_readiness


def _panel(folder: Path, amount=40, *, partial=True):
    folder.mkdir(parents=True, exist_ok=True)
    reports = []
    for y in range(2022, 2026):
        reports.append({
            'reporting_year': y, 'snapshot_date': f'{y+1}-08-10',
            'complete_scan': not partial or y == 2024,
            'requested': amount, 'found': amount,
        })
    provenance = {
        'reporting_years_requested': [2022, 2023, 2024, 2025],
        'archive_reports': reports,
        'archive_errors': [],
    }
    (folder/'provenance.json').write_text(json.dumps(provenance), encoding='utf-8')
    with (folder/'panel.csv').open('w', encoding='utf-8', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=[
            'inn', 'employee_year', 'employee_count', 'snapshot_date',
            'region_code', 'okved_code', 'features_verified_prior',
        ], delimiter=';')
        writer.writeheader()
        for i in range(amount):
            for year in range(2022, 2026):
                writer.writerow({
                    'inn': f'{i:010d}', 'employee_year': year,
                    'employee_count': 4 if i % 2 else 23,
                    'snapshot_date': f'{year+1}-08-10',
                    'region_code': '77', 'okved_code': '62.01',
                    'features_verified_prior': 'True',  # untrusted flag is ignored
                })


def test_local_panel_has_nonzero_readiness_but_training_remains_blocked(tmp_path):
    _panel(tmp_path)
    result = local_transition_readiness(tmp_path)
    assert result['source_type'] == 'local_fns_research'
    assert result['eligible_samples'] == 80
    assert result['unique_employers'] == 40
    assert result['panel_employers'] == 40
    assert result['candidate_train_examples'] == 40
    assert result['candidate_test_examples'] == 40
    assert result['three_year_examples_by_anchor_year'] == {'2023': 40, '2024': 40}
    assert result['training_allowed'] is False
    assert result['split']['ready'] is False
    assert result['split']['provenance_verified'] is False
    assert any('неполные' in reason.lower() for reason in result['split']['reasons'])
    assert 'samples' not in result and 'train' not in result['split']
    assert 'test' not in result['split']


def test_even_complete_archives_do_not_self_approve_ml(tmp_path):
    _panel(tmp_path, partial=False)
    result = local_transition_readiness(tmp_path)
    assert result['eligible_samples'] == 80
    assert result['training_allowed'] is False
    assert any('офлайн' in reason.lower() for reason in result['split']['reasons'])


def test_partial_or_invalid_panel_fails_closed(tmp_path):
    (tmp_path/'panel.csv').write_text('inn;employee_year\n', encoding='utf-8')
    assert local_transition_readiness(tmp_path)['training_allowed'] is False
    _panel(tmp_path)
    (tmp_path/'provenance.json').write_text('{broken', encoding='utf-8')
    result = local_transition_readiness(tmp_path)
    assert result['eligible_samples'] == 0
    assert result['training_allowed'] is False
    assert result['split']['reasons']


def test_transition_endpoints_choose_local_panel_and_keep_ml_blocked(tmp_path, monkeypatch):
    # Avoid PostgreSQL imports by invoking handlers after import and replacing
    # the DB adapter; this also ensures no accidental DB read of mixed sources.
    import importlib
    import sys
    import types
    from sqlalchemy import create_engine
    from sqlalchemy.pool import StaticPool
    db = types.ModuleType('database')
    db.engine = create_engine('sqlite+pysqlite:///:memory:', poolclass=StaticPool)
    monkeypatch.setitem(sys.modules, 'database', db)
    sys.modules.pop('api.forecast_gate_v42', None)
    api = importlib.import_module('api.forecast_gate_v42')
    _panel(tmp_path)
    monkeypatch.setattr(api, 'LOCAL_FNS_DIR', tmp_path)
    monkeypatch.setattr(api, '_history_rows', lambda: (_ for _ in ()).throw(AssertionError('unexpected DB read')))
    app = FastAPI()
    app.include_router(api.router)
    client = TestClient(app)
    resp = client.get('/api/v42/transition-readiness')
    assert resp.status_code == 200
    data = resp.json()
    assert data['source_type'] == 'local_fns_research'
    assert data['eligible_samples'] == 80
    assert data['candidate_train_examples'] == 40
    assert data['candidate_test_examples'] == 40
    assert data['training_allowed'] is False
    assert 'samples' not in data
    assert '0000000000' not in resp.text
    rejected = client.get('/api/v42/transition-experiment')
    assert rejected.status_code == 409
    assert rejected.json()['detail']['reasons']


def test_readiness_with_reported_four_year_panel_sizes(tmp_path):
    """Reproduce the reported aggregate counts, without claiming real FNS data."""
    years_to_inns = {
        2022: set(range(120)),
        2023: set(range(108)) | set(range(120, 395)),
        2024: set(range(1000)),
        2025: set(range(32)) | set(range(120, 130)) | set(range(700, 715)),
    }
    assert [len(years_to_inns[y]) for y in range(2022, 2026)] == [120, 383, 1000, 57]
    metadata = {
        'reporting_years_requested': [2022, 2023, 2024, 2025],
        'archive_errors': [],
        'archive_reports': [
            {'reporting_year': y, 'snapshot_date': f'{y+1}-08-10',
             'requested': 1000, 'found': len(inns), 'complete_scan': y == 2024}
            for y, inns in years_to_inns.items()
        ],
    }
    (tmp_path/'provenance.json').write_text(json.dumps(metadata), encoding='utf-8')
    with (tmp_path/'panel.csv').open('w', encoding='utf-8', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=[
            'inn', 'employee_year', 'employee_count', 'snapshot_date',
            'region_code', 'okved_code', 'features_verified_prior',
        ], delimiter=';')
        writer.writeheader()
        for year, inns in years_to_inns.items():
            for i in sorted(inns):
                writer.writerow({
                    'inn': f'{i:010d}', 'employee_year': year,
                    'employee_count': 11 + i % 23, 'snapshot_date': f'{year+1}-08-10',
                    'region_code': '77', 'okved_code': '62.01',
                    'features_verified_prior': 'False',
                })
    result = local_transition_readiness(tmp_path)
    assert result['panel_employers'] == 1000
    assert result['employers_by_year'] == {'2022': 120, '2023': 383, '2024': 1000, '2025': 57}
    assert result['candidate_train_examples'] == 108
    assert result['candidate_test_examples'] == 42
    assert result['eligible_samples'] == 150
    assert result['unique_employers'] == 118
    assert result['training_allowed'] is False
