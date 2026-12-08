"""V31: no false training approval, no temporal or employer leakage."""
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
    sys.modules.pop('services.outcome_dataset_service',None)
    module=importlib.import_module('services.outcome_dataset_service')
    yield module
    sys.modules.pop('services.outcome_dataset_service',None)
    database.engine.dispose()

SNAP=date(2026,1,1)
def row(n, month=2, status='WON', scenario='B2B', result_date=None, region='50', okved='62.01'):
    contact=date(2026,month,5)
    return dict(inn=f'{n:010d}',scenario=scenario,contact_date=contact,
                status=status,result_date=result_date if result_date is not None else date(2026,month,6),
                document_ref='CRM-1',result_document_ref='CRM-2',
                region_code=region,okved_code=okved)

def test_empty(svc):
    result=svc.prepare_rows([],SNAP)
    assert result['B2B']['qualified_unique']==0
    assert result['PAYROLL']['training_approved'] is False
    assert not result['B2B']['thresholds_met']

def test_missing_features_pending_late_snapshot(svc):
    r1=row(1,region=None)
    r2=row(2,status='CONTACTED')
    r3=row(3);r3['contact_date']=date(2025,12,5)
    r=svc.prepare_rows([r1,r2,r3],SNAP)['B2B']
    assert r['excluded']['missing_features']==1
    assert r['excluded']['awaiting_result']==1
    assert r['excluded']['snapshot_after_contact']==1
    assert r['qualified_unique']==0

def test_employer_disjoint_with_duplicates(svc):
    rows=[row(1,month=2),row(1,month=4),row(2,month=2),row(3,month=4)]
    r=svc.prepare_rows(rows,SNAP)['B2B']
    assert r['excluded']['excluded_duplicate_rows']==2
    assert r['qualified_unique']==2
    assert r['train']['count']==1 and r['test']['count']==1

def test_temporal_split_and_late_label(svc):
    rows=[row(1,month=2,result_date=date(2026,5,8)),row(2,month=3),row(3,month=4)]
    r=svc.prepare_rows(rows,SNAP)['B2B']
    assert r['excluded']['training_label_not_known_by_test_start']==1
    assert r['train']['count']==1 and r['test']['count']==1

def test_thresholds_but_no_approval(svc):
    rows=[row(i+1,month=2+(i%4),status='WON' if (i//4)%2 else 'LOST') for i in range(120)]
    r=svc.prepare_rows(rows,SNAP)['B2B']
    assert r['train']['count']==90
    assert r['test']['count']==30
    assert r['thresholds_met']
    assert r['training_approved'] is False
    assert r['train_preview'][0]['label'] in (0,1)
    assert len(r['train_preview'])==10

def test_status_doc_and_scenario(svc):
    incomplete=row(1)
    incomplete['result_document_ref']=''
    invalid=row(2)
    invalid['result_date']=date(2026,1,1)
    valid=row(3,scenario='PAYROLL')
    report=svc.prepare_rows([incomplete,invalid,valid],SNAP)
    assert report['B2B']['excluded']['missing_evidence']==1
    assert report['B2B']['excluded']['invalid_result_date']==1
    assert report['PAYROLL']['qualified_unique']==1
    assert report['B2B']['qualified_unique']==0

def test_api_422(monkeypatch):
    from api import outcome_dataset
    monkeypatch.setattr(outcome_dataset.outcome_dataset_service,'dataset_report',lambda n: (_ for _ in ()).throw(ValueError('Ошибка')))
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as exc:
        outcome_dataset.report(6)
    assert exc.value.status_code==422
