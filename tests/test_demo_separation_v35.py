"""V35 checks training separation on isolated SQLite, not a user's records."""
from datetime import date
from sqlalchemy import text
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_outcome_import_audit_v33 import env, CSV


def test_demo_import_is_tagged_and_visible_in_audit(env):
    service, _, engine = env
    result = service.process_csv(batch_id=6,filename='example.csv',content=CSV,dry_run=False,is_demo=True)
    assert result['is_demo'] is True
    records = service.audit_history(6)['imports']
    assert len(records)==1 and records[0]['is_demo'] is True
    with engine.connect() as c:
        assert c.execute(text('select is_demo from outcome_import_audit')).scalar() == 1
        assert c.execute(text('select count(*) from business_outcome')).scalar()==2


def test_demo_rows_excluded_from_all_ml_reports(env):
    service, _, engine=env
    service.process_csv(batch_id=6, filename='example.csv',content=CSV,dry_run=False,is_demo=True)
    from services.outcome_service import non_demo_outcome, outcome_table, report
    from sqlalchemy import select, func
    with engine.connect() as c:
        assert c.execute(select(func.count()).select_from(outcome_table).where(non_demo_outcome())).scalar()==0
    assert report(6)['by_scenario']['B2B']['demo']==1
    assert report(6)['by_scenario']['B2B']['WON']==0
    from services.outcome_readiness_service import readiness
    from services.outcome_temporal_service import temporal_report
    from services.outcome_dataset_service import dataset_report
    from services.outcome_feature_timing_service import timing_report
    for fn in [readiness,temporal_report,dataset_report,timing_report]:
        result=fn(6)
        assert result['by_scenario']['B2B'] is not None
    assert readiness(6)['by_scenario']['B2B']['contacts']==0
    assert temporal_report(6)['by_scenario']['B2B']['contacts']==0
    assert dataset_report(6)['by_scenario']['B2B']['contacts']==0
    assert timing_report(6)['by_scenario']['B2B']['events']==0


def test_demo_and_real_are_separate(env):
    service, _, engine=env
    service.process_csv(batch_id=6,filename='example.csv',content=CSV,dry_run=False,is_demo=True)
    with engine.begin() as c:
        c.execute(text("INSERT INTO business_outcome (batch_id,employer_id,scenario,contact_date,status,result_date,document_ref,result_document_ref) VALUES (6,1,'B2B','2026-11-20','WON','2026-11-21','CRM-REAL-1','CRM-REAL-1')"))
    from services.outcome_service import non_demo_outcome, outcome_table
    from sqlalchemy import select, func
    with engine.connect() as c:
        assert c.execute(select(func.count()).select_from(outcome_table).where(non_demo_outcome())).scalar()==1


def test_api_requires_real_confirmation_or_demo_flag(env):
    _,api,engine=env
    app=FastAPI();app.include_router(api.router);client=TestClient(app)
    def call(**kw):
        return client.post('/api/outcome-csv/import',data={'batch_id':'6','dry_run':'false',**kw},files={'file':('example.csv',CSV,'text/csv')})
    assert call().status_code==422
    assert call(is_demo='true',confirmed_real='true').status_code==422
    assert call(is_demo='true').status_code==200
    with engine.connect() as c:
        assert c.execute(text('select count(*) from outcome_import_audit')).scalar()==1


def test_preview_does_not_write_even_demo(env):
    service,_,engine=env
    result=service.process_csv(batch_id=6,filename='example.csv',content=CSV,dry_run=True,is_demo=True)
    assert result['is_demo'] and result['dry_run']
    with engine.connect() as c:
        assert c.execute(text('select count(*) from outcome_import_audit')).scalar()==0


def test_demo_flag_is_supported_in_sql_predicate(env):
    service,_,engine=env
    service.process_csv(batch_id=6,filename='example.csv',content=CSV,dry_run=False,is_demo=False)
    from services.outcome_service import non_demo_outcome,outcome_table
    from sqlalchemy import func, select
    with engine.connect() as c:
        assert c.execute(select(func.count()).select_from(outcome_table).where(non_demo_outcome())).scalar()==0
    # V36: only an explicitly documented operator review permits imported records.
    imported=service.audit_history(6)['imports'][0]['import_id']
    service.review_import(batch_id=6,import_id=imported,decision='REVIEWED',evidence_ref='CRM-check-2026')
    with engine.connect() as c:
        assert c.execute(select(func.count()).select_from(outcome_table).where(non_demo_outcome())).scalar()==2
