"""Conservative immutable audit for a saved FNS historical cohort batch."""
from __future__ import annotations
from datetime import date
import hashlib
import json
from sqlalchemy import Table, Column, MetaData, BigInteger, Integer, String, Date, DateTime, Boolean, ForeignKey, func, insert, select
from sqlalchemy.orm import Session

metadata=MetaData()
source_table=Table('historical_batch_source',metadata,
    Column('batch_id',BigInteger,ForeignKey('import_batch.batch_id'),primary_key=True),
    Column('source_url',String,nullable=False),
    Column('snapshot_date',Date,nullable=False),
    Column('reporting_year',Integer,nullable=False),
    Column('source_index_verified',Boolean,nullable=False),
    Column('verification_method',String(50),nullable=False),
    Column('cohort_size',Integer,nullable=False),
    Column('matched_count',Integer,nullable=False),
    Column('member_count',Integer,nullable=False),
    Column('sample_sha256',String(64),nullable=False),
    Column('created_at',DateTime(timezone=True),server_default=func.now(),nullable=False))


def digest_rows(rows:list[dict])->str:
    # A stable digest of exactly the selected observations, not of the full ZIP.
    simplified=[{'inn':r['inn'],'employee_year':r['employee_year'],
        'employee_count':r.get('employee_count'), 'snapshot_date':r['snapshot_date']}
        for r in sorted(rows,key=lambda x:x['inn'])]
    return hashlib.sha256(json.dumps(simplified,ensure_ascii=False,sort_keys=True,
        separators=(',',':')).encode('utf-8')).hexdigest()


def record_source(engine, *, batch_id:int, source_url:str, snapshot_date:date,
                  rows:list[dict],cohort_size:int,member_count:int,index_verified:bool)->None:
    if batch_id <= 0 or not rows or not 1<=len(rows)<=cohort_size<=1000:
        raise ValueError('Некорректная историческая выборка.')
    # Revalidate the official source URL syntax independently of the CLI.
    from urllib.parse import urlsplit
    from services.fns_historical_cohort import normalize_cohort
    import re
    parsed=urlsplit(source_url)
    if (parsed.scheme!='https' or parsed.netloc!='file.nalog.ru'
        or not parsed.path.startswith('/opendata/7707329152-rsmp/')
        or parsed.query or parsed.fragment or
        re.fullmatch(r'data-\d{8}-structure-\d{8}\.zip',parsed.path.rsplit('/',1)[-1]) is None):
        raise ValueError('Недопустимый адрес источника ФНС.')
    if any(r['snapshot_date']!=snapshot_date.isoformat() for r in rows):
        raise ValueError('Несогласованные даты публикаций.')
    if not isinstance(index_verified,bool):
        raise ValueError('Некорректный признак источника.')
    year=snapshot_date.year-(1 if snapshot_date.month>=7 else 2)
    if any(r['employee_year']!=year for r in rows):
        raise ValueError('Отчетный год не соответствует публикации.')
    with Session(engine) as session:
        if session.execute(select(source_table.c.batch_id).where(source_table.c.batch_id==batch_id)).first():
            raise ValueError('Подтверждение источника для загрузки уже сохранено.')
        session.execute(insert(source_table).values(batch_id=batch_id,source_url=source_url,
            snapshot_date=snapshot_date,reporting_year=year,
            source_index_verified=index_verified,
            verification_method='OFFICIAL_PASSPORT_INDEX' if index_verified else 'URL_ONLY_UNVERIFIED',
            cohort_size=cohort_size,matched_count=len(rows),member_count=member_count,
            sample_sha256=digest_rows(rows)))
        session.commit()
