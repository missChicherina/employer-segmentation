"""Immutable source attestation schema in a temporary SQLite database."""
from datetime import date
import types,sys
import pytest
from sqlalchemy import create_engine, text
from services.fns_history_provenance import metadata,source_table,record_source,digest_rows


def test_source_manifest_recorded_once_and_url_checked():
    engine=create_engine('sqlite+pysqlite:///:memory:')
    with engine.begin() as con:
        con.execute(text('CREATE TABLE import_batch(batch_id INTEGER PRIMARY KEY)'))
        con.execute(text('INSERT INTO import_batch VALUES (42)'))
    metadata.reflect(bind=engine,only=['import_batch'])
    metadata.create_all(engine)
    rows=[{'inn':'7707083893','employee_year':2025,'employee_count':25,'snapshot_date':'2026-08-10'}]
    kwargs=dict(batch_id=42,source_url='https://file.nalog.ru/opendata/7707329152-rsmp/data-10082026-structure-12052026.zip',
        snapshot_date=date(2026,8,10),rows=rows,cohort_size=1,member_count=4,index_verified=True)
    record_source(engine,**kwargs)
    with engine.connect() as con:
        result=con.execute(text('SELECT source_index_verified, reporting_year, sample_sha256 FROM historical_batch_source')).first()
    assert result[0]==1 and result[1]==2025 and result[2]==digest_rows(rows)
    with pytest.raises(ValueError,match='уже сохранено'):
        record_source(engine,**kwargs)
    engine.dispose()


def test_reject_untrusted_host():
    with pytest.raises(ValueError,match='источника ФНС'):
        record_source(None,batch_id=1,source_url='https://attacker.example/opendata/7707329152-rsmp/data-10082026-structure-12052026.zip',
            snapshot_date=date(2026,8,10),rows=[{'inn':'7707083893','employee_year':2025,'employee_count':2,'snapshot_date':'2026-08-10'}],
            cohort_size=1,member_count=1,index_verified=True)
