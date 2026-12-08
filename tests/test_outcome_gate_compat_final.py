"""Database-independent regression for the V35/V36 candidate gate."""
import importlib
import sys
import types

from sqlalchemy import create_engine, select, func, text


def test_candidate_gate_does_not_promote_demo_or_unreviewed(monkeypatch):
    db = types.ModuleType('database')
    db.engine = create_engine('sqlite+pysqlite:///:memory:')
    monkeypatch.setitem(sys.modules, 'database', db)
    previous = sys.modules.pop('services.outcome_service', None)
    try:
        svc = importlib.import_module('services.outcome_service')
        with db.engine.begin() as conn:
            conn.execute(text('CREATE TABLE import_batch(batch_id INTEGER PRIMARY KEY)'))
            conn.execute(text('CREATE TABLE employer(employer_id INTEGER PRIMARY KEY)'))
            conn.execute(text('INSERT INTO import_batch VALUES (6)'))
            conn.execute(text('INSERT INTO employer VALUES (1)'))
        svc.metadata.reflect(bind=db.engine, only=["import_batch", "employer"])
        svc.metadata.create_all(db.engine)
        with db.engine.begin() as conn:
            conn.execute(text("INSERT INTO outcome_import_audit(import_id,batch_id,sha256,record_count,b2b_count,payroll_count,pending_count,won_count,lost_count,late_snapshot_count,is_demo) VALUES (1,6,'a',1,1,0,0,1,0,0,1),(2,6,'b',1,1,0,0,1,0,0,0),(3,6,'c',1,1,0,0,1,0,0,0),(4,6,'d',1,1,0,0,1,0,0,0)"))
            conn.execute(text("INSERT INTO outcome_source_review(import_id,decision,evidence_ref) VALUES (1,'REVIEWED','manual test'),(2,'REVIEWED','manual test'),(4,'REJECTED','manual test')"))
            for idx, imported in enumerate([None,1,2,3,4], 1):
                conn.execute(text("INSERT INTO business_outcome(outcome_id,batch_id,employer_id,import_id,scenario,contact_date,status,document_ref) VALUES (:id,6,1,:import_id,'B2B','2026-01-0' || :id,'WON','reference')"), {'id':idx, 'import_id':imported})
            rows = conn.execute(select(svc.outcome_table.c.outcome_id).where(svc.non_demo_outcome()).order_by(svc.outcome_table.c.outcome_id)).scalars().all()
        assert rows == [1,3]  # manual event and explicitly reviewed real import only
    finally:
        sys.modules.pop('services.outcome_service', None)
        if previous is not None:
            sys.modules['services.outcome_service'] = previous
        db.engine.dispose()
