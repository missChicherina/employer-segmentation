"""V36: isolated source review tests, never user CRM records."""
from sqlalchemy import select,func,text
from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from test_outcome_import_audit_v33 import env, CSV


def test_unreviewed_import_excluded(env):
    svc,_,engine=env
    saved=svc.process_csv(batch_id=6,filename='case.csv',content=CSV,dry_run=False)
    from services.outcome_service import non_demo_outcome,outcome_table
    with engine.connect() as c:
        assert c.execute(select(func.count()).select_from(outcome_table).where(non_demo_outcome())).scalar()==0
    a=svc.audit_history(6)['imports'][0]
    assert a['review_decision']=='UNREVIEWED' and a['import_id']==saved['import_id']


def test_manual_review_unlocks_candidates_but_is_not_authenticity_proof(env):
    svc,_,engine=env
    saved=svc.process_csv(batch_id=6,filename='case.csv',content=CSV,dry_run=False)
    resp=svc.review_import(batch_id=6,import_id=saved['import_id'],decision='REVIEWED',evidence_ref='Internal review register #123')
    assert resp['decision']=='REVIEWED' and 'автоматически' in resp['note']
    from services.outcome_service import non_demo_outcome,outcome_table
    with engine.connect() as c:
        assert c.execute(select(func.count()).select_from(outcome_table).where(non_demo_outcome())).scalar()==2
    a=svc.audit_history(6)['imports'][0]
    assert a['review_decision']=='REVIEWED' and a['reviewed_at']
    with pytest.raises(ValueError,match='уже записано'):
        svc.review_import(batch_id=6,import_id=saved['import_id'],decision='REJECTED',evidence_ref='Internal review register #456')


def test_rejection_never_unlocks(env):
    svc,_,engine=env
    saved=svc.process_csv(batch_id=6,filename='case.csv',content=CSV,dry_run=False)
    svc.review_import(batch_id=6,import_id=saved['import_id'],decision='REJECTED',evidence_ref='Rejected by CRM control')
    from services.outcome_service import non_demo_outcome,outcome_table
    with engine.connect() as c:
        assert c.execute(select(func.count()).select_from(outcome_table).where(non_demo_outcome())).scalar()==0


def test_demo_cannot_be_promoted(env):
    svc,_,engine=env
    saved=svc.process_csv(batch_id=6,filename='case.csv',content=CSV,dry_run=False,is_demo=True)
    with pytest.raises(ValueError,match='Учебный импорт'):
        svc.review_import(batch_id=6,import_id=saved['import_id'],decision='REVIEWED',evidence_ref='Internal review register #123')
    assert svc.audit_history(6)['imports'][0]['review_decision']=='UNREVIEWED'


def test_batch_mismatch_no_write(env):
    svc,_,engine=env
    saved=svc.process_csv(batch_id=6,filename='case.csv',content=CSV,dry_run=False)
    with pytest.raises(ValueError,match='не найден'):
        svc.review_import(batch_id=7,import_id=saved['import_id'],decision='REVIEWED',evidence_ref='Internal review register #123')
    with engine.connect() as c:
        assert c.execute(text('select count(*) from outcome_source_review')).scalar()==0


def test_api_validation_and_one_time_commit(env):
    svc,api,_=env
    saved=svc.process_csv(batch_id=6,filename='case.csv',content=CSV,dry_run=False)
    app=FastAPI();app.include_router(api.router)
    cli=TestClient(app)
    url=f"/api/outcome-csv/audit/{saved['import_id']}/review"
    assert cli.post(url,json={'batch_id':6,'decision':'UNKNOWN','evidence_ref':'Internal register #1'}).status_code==422
    assert cli.post(url,json={'batch_id':6,'decision':'REVIEWED','evidence_ref':'x'}).status_code==422
    response=cli.post(url,json={'batch_id':6,'decision':'REVIEWED','evidence_ref':'Internal register #1'})
    assert response.status_code==200,response.text
    assert cli.post(url,json={'batch_id':6,'decision':'REVIEWED','evidence_ref':'Internal register #2'}).status_code==422
