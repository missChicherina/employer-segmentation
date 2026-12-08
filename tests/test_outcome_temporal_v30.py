"""V30: deterministic unit and API tests with an isolated database."""
import importlib
import sys
import types
from datetime import date
import pytest
from sqlalchemy import create_engine

@pytest.fixture
def svc(monkeypatch):
    database=types.ModuleType('database')
    database.engine=create_engine('sqlite+pysqlite:///:memory:')
    monkeypatch.setitem(sys.modules,'database',database)
    sys.modules.pop('services.outcome_temporal_service',None)
    module=importlib.import_module('services.outcome_temporal_service')
    yield module
    sys.modules.pop('services.outcome_temporal_service',None)
    database.engine.dispose()

SNAP=date(2026,1,1)
def row(n=1,scenario='B2B',status='WON',month=2,doc='CRM-1',result_doc='CRM-2',when=None):
    contact=when or date(2026,month,5)
    return dict(inn=f'{n:010d}',scenario=scenario,status=status,contact_date=contact,
                result_date=date(contact.year,contact.month,6) if status!='CONTACTED' else None,
                document_ref=doc,result_document_ref=result_doc if status!='CONTACTED' else None)

def test_empty(svc):
    r=svc.audit_timeline([],SNAP)
    assert r['B2B']['train']['count']==0
    assert not r['PAYROLL']['preliminary_split_possible']
    assert r['B2B']['training_approved'] is False

def test_snapshot_after_contact_and_pending(svc):
    rows=[row(1,status='CONTACTED'),row(2,when=date(2025,12,5))]
    r=svc.audit_timeline(rows,SNAP)['B2B']
    assert r['excluded']['pending']==1
    assert r['excluded']['snapshot_after_contact']==1
    assert r['unique_employers']==0

def test_deduplicate_and_avoid_cross_split(svc):
    rows=[row(1,month=2),row(1,month=4),row(2,month=2)]
    r=svc.audit_timeline(rows,SNAP)['B2B']
    assert r['excluded']['duplicate_employer_rows']==2
    assert r['unique_employers']==1
    assert r['test']['count']==0

def test_temporal_month_holdout_and_thresholds(svc):
    rows=[row(n=i+1,month=2+i%4,status='WON' if (i//4)%2 else 'LOST') for i in range(120)]
    r=svc.audit_timeline(rows,SNAP)['B2B']
    assert r['months']==4
    assert r['train']['count']==90 and r['test']['count']==30
    assert r['cutoff_test_month']=='2026-05'
    assert r['preliminary_split_possible']
    assert not r['training_approved']

def test_no_future_label_leakage_or_fake_split(svc):
    rows=[row(i+1,month=2) for i in range(100)]
    r=svc.audit_timeline(rows,SNAP)['B2B']
    assert r['train']['count']==0 and r['test']['count']==0
    assert not r['preliminary_split_possible']

def test_independent_scenarios_and_missing_documents(svc):
    rows=[row(1),row(1,scenario='PAYROLL'),row(2,doc='')]
    r=svc.audit_timeline(rows,SNAP)
    assert r['B2B']['unique_employers']==1
    assert r['PAYROLL']['unique_employers']==1
    assert r['B2B']['excluded']['missing_documents']==1

def test_api_422(monkeypatch):
    from api import outcome_temporal
    monkeypatch.setattr(outcome_temporal.outcome_temporal_service,'temporal_report',lambda x: (_ for _ in ()).throw(ValueError('нет')))
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as exc:
        outcome_temporal.report(5)
    assert exc.value.status_code==422

def test_label_that_becomes_known_after_test_starts_is_excluded(svc):
    rows=[row(1,month=2),row(2,month=3),row(3,month=4)]
    # A training contact can happen in February, but its outcome was known only in May.
    rows[0]['result_date']=date(2026,5,2)
    report=svc.audit_timeline(rows,SNAP)['B2B']
    assert report['excluded']['train_result_not_known_before_test']==1
    assert report['train']['count']==1
    assert report['test']['count']==1
