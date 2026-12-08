"""Tests for employer-level reporting-year history, never a prediction."""
from test_history_audit_v20 import audit  # Shared in-memory database fixture.
from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest


def test_repeated_publications_are_not_yearly_growth(audit):
    service, _ = audit
    result = service.employer_timeline('2222222222')
    assert result['snapshot_count'] == 2
    assert result['distinct_year_count'] == 1
    assert result['conflicting_year_count'] == 1
    assert result['transitions'] == []
    assert result['reporting_years'][0]['employee_count'] is None
    assert result['prediction_ready'] is False


def test_conflicting_year_excluded_from_transition(audit):
    service, _ = audit
    result = service.employer_timeline('1111111111')
    assert result['distinct_year_count'] == 2
    assert result['conflicting_year_count'] == 1
    assert result['transitions'] == []
    assert len(result['reporting_years'][1]['batch_ids']) == 2


def test_no_headcount_and_no_observations(audit):
    service, _ = audit
    result = service.employer_timeline('3333333333')
    assert result['snapshot_count'] == 2
    assert result['distinct_year_count'] == 0
    assert result['transitions'] == []
    with pytest.raises(LookupError):
        service.employer_timeline('9999999999')
    with pytest.raises(ValueError):
        service.employer_timeline('bad')


def test_api_validation_and_conflicts(audit):
    _, api = audit
    app = FastAPI()
    app.include_router(api.router)
    client = TestClient(app)
    response = client.get('/api/history-audit/employer/1111111111')
    assert response.status_code == 200
    assert response.json()['conflicting_year_count'] == 1
    assert client.get('/api/history-audit/employer/123').status_code == 422
    assert client.get('/api/history-audit/employer/9999999999').status_code == 404


def test_clean_consecutive_transition(audit):
    service, _ = audit
    from sqlalchemy import text
    from database import engine
    with engine.begin() as conn:
        conn.execute(text('DELETE FROM employer_observation WHERE observation_id=8'))
    result = service.employer_timeline('1111111111')
    assert result['conflicting_year_count'] == 0
    assert len(result['transitions']) == 1
    event = result['transitions'][0]
    assert (event['from_year'], event['to_year'], event['delta']) == (2023, 2024, 10)
    assert (event['from_segment'], event['to_segment']) == ('S1', 'S2')
    assert event['consecutive_years'] is True
