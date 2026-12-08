"""V29 verifies conservative label diagnostics, not model accuracy."""
from datetime import date
import importlib
import sys
import types
import pytest
from sqlalchemy import create_engine

@pytest.fixture
def svc(monkeypatch):
    database = types.ModuleType('database')
    database.engine = create_engine('sqlite+pysqlite:///:memory:')
    monkeypatch.setitem(sys.modules, 'database', database)
    sys.modules.pop('services.outcome_readiness_service', None)
    module = importlib.import_module('services.outcome_readiness_service')
    yield module.assess_records
    sys.modules.pop('services.outcome_readiness_service', None)
    database.engine.dispose()

SNAP = date(2026, 1, 1)

def item(inn='1234567890', scenario='B2B', status='WON', contact_date=date(2026,2,2), result_date=date(2026,2,3), doc='CRM-1', result_doc='CRM-2'):
    return dict(inn=inn,scenario=scenario,status=status,contact_date=contact_date,result_date=result_date,document_ref=doc,result_document_ref=result_doc)

def test_empty(svc):
    result=svc([],SNAP)
    assert not result['B2B']['thresholds_met']
    assert result['PAYROLL']['independent_labeled']==0
    assert result['B2B']['training_approved'] is False

def test_pending_and_post_snapshot(svc):
    data=[item(status='CONTACTED',result_date=None,result_doc=None), item(inn='1111111111',contact_date=date(2025,12,1),result_date=date(2025,12,2))]
    r=svc(data,SNAP)['B2B']
    assert r['pending']==1 and r['excluded_without_eligible_snapshot_or_evidence']==1
    assert r['independent_labeled']==0

def test_duplicates_excluded(svc):
    data=[item(),item(contact_date=date(2026,3,1),result_date=date(2026,3,3)),item(inn='1111111111',status='LOST')]
    r=svc(data,SNAP)['B2B']
    assert r['repeated_employers']==1 and r['independent_labeled']==1
    assert r['independent_lost']==1

def test_scenarios_independent(svc):
    data=[item(),item(scenario='PAYROLL',status='LOST')]
    r=svc(data,SNAP)
    assert r['B2B']['independent_won']==1
    assert r['PAYROLL']['independent_lost']==1

def test_thresholds_and_manual_gate(svc):
    rows=[]
    for n in range(100):
        month=(n%4)+2
        rows.append(item(inn=str(1000000000+n),status='WON' if n<50 else 'LOST',contact_date=date(2026,month,2),result_date=date(2026,month,3)))
    r=svc(rows,SNAP)['B2B']
    assert r['thresholds_met'] and r['independent_labeled']==100
    assert r['training_approved'] is False
    assert r['calendar_months']==4

def test_no_automatic_training_when_one_class(svc):
    rows=[item(inn=str(1000000000+n),contact_date=date(2026,n%3+2,2),result_date=date(2026,n%3+2,3)) for n in range(100)]
    r=svc(rows,SNAP)['B2B']
    assert not r['thresholds_met'] and r['independent_lost']==0
