"""V34. Feature timing audit remains read-only and never approves training."""
import importlib
import sys
import types
from datetime import date
import pytest
from sqlalchemy import create_engine

@pytest.fixture
def service(monkeypatch):
    database = types.ModuleType('database')
    database.engine = create_engine('sqlite+pysqlite:///:memory:')
    monkeypatch.setitem(sys.modules, 'database', database)
    sys.modules.pop('services.outcome_feature_timing_service', None)
    module = importlib.import_module('services.outcome_feature_timing_service')
    yield module
    sys.modules.pop('services.outcome_feature_timing_service', None)
    database.engine.dispose()


def event(idx, scenario='B2B', contact=date(2026, 11, 12), status='WON',
          result=date(2026, 11, 14), region='50', okved='62.01', document='CRM-123'):
    return dict(outcome_id=idx, scenario=scenario, contact_date=contact,
                status=status, result_date=result, result_document_ref=document,
                region_code=region, okved_code=okved)


def test_empty(service):
    data = service.inspect_events([], date(2026, 11, 10))
    assert data['B2B']['events'] == 0
    assert data['PAYROLL']['training_approved'] is False
    assert data['B2B']['publication_time_verified'] == 0


def test_valid_dates_do_not_verify_publication(service):
    data = service.inspect_events([event(1)], date(2026, 11, 10))['B2B']
    assert data['snapshot_not_after_contact'] == 1
    assert data['issues'] == {}
    assert data['training_approved'] is False
    assert data['publication_time_verified'] == 0


def test_later_snapshot_and_missing_features(service):
    data = service.inspect_events([event(1, contact=date(2026, 11, 1), region=None, okved=None)], date(2026, 11, 10))['B2B']
    assert data['issues']['snapshot_after_contact'] == 1
    assert data['issues']['region_missing'] == 1
    assert data['issues']['okved_missing'] == 1


def test_pending_is_not_label(service):
    data = service.inspect_events([event(1, status='CONTACTED', result=None, document=None)], date(2026, 11, 10))['B2B']
    assert data['issues']['outcome_pending'] == 1
    assert 'invalid_result_date' not in data['issues']


def test_invalid_result_and_missing_evidence(service):
    data = service.inspect_events([event(1, result=date(2026, 11, 11), document=None)], date(2026, 11, 10))['B2B']
    assert data['issues']['invalid_result_date'] == 1
    assert data['issues']['missing_outcome_evidence'] == 1


def test_scenarios_are_isolated_and_samples_bounded(service):
    events = [event(i, scenario='B2B') for i in range(20)] + [event(99,scenario='PAYROLL',okved=None)]
    data = service.inspect_events(events, date(2026, 11, 10))
    assert data['B2B']['events'] == 20
    assert len(data['B2B']['examples']) == 10
    assert data['PAYROLL']['issues']['okved_missing'] == 1
    assert data['B2B']['issues'] == {}


def test_api_validation(monkeypatch):
    from api import outcome_feature_timing
    monkeypatch.setattr(outcome_feature_timing.service, 'timing_report',
                        lambda n: (_ for _ in ()).throw(ValueError('Ошибка')))
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as exc:
        outcome_feature_timing.report(6)
    assert exc.value.status_code == 422
