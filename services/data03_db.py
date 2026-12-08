"""Bind controlled experiment to selected PostgreSQL snapshots and demo imports.
The fixture is an identity/provenance guard, not a replacement for database rows.
"""
from datetime import date
from decimal import Decimal
from hashlib import sha256
from sqlalchemy import select
from sqlalchemy.orm import Session
from services.data03_ml import ROOT, indexed, read, run


def verify_snapshot(actual, expected):
    fields=('employee_count','employee_year','region_code','okved_code','sme_category')
    if actual.keys()!=expected.keys() or any(any(actual[k][f]!=expected[k][f] for f in fields) for k in actual):
        raise ValueError('Выбранная загрузка не совпадает с контрольным срезом DATA-03.')


def load_snapshot(session, batch_id, year):
    from models import Employer, EmployerObservation, ImportBatch
    batch=session.get(ImportBatch,batch_id)
    if batch is None or batch.status!='COMPLETED' or batch.snapshot_date!=date(year+1,8,10):
        raise ValueError(f'Выберите завершенный срез за {year} год с датой 10.08.{year+1}.')
    records=session.execute(select(Employer.inn,EmployerObservation).join(EmployerObservation,
        Employer.employer_id==EmployerObservation.employer_id).where(EmployerObservation.batch_id==batch_id)).all()
    fields=('employee_count','employee_year','region_code','okved_code','sme_category')
    actual={inn:{f:str(getattr(row,f)) if getattr(row,f) is not None else '' for f in fields} for inn,row in records}
    if len(actual)!=len(records):
        raise ValueError('В загрузке повторяются ИНН.')
    verify_snapshot(actual,indexed(f'{year}_employers.csv'))
    return actual


def load_bank_inputs(session,batch_id):
    from models import Employer
    from services.outcome_service import outcome_table as o, import_audit_table as a
    from services.enrichment_service import records_table as e, imports_table as i
    crm_hash=sha256((ROOT/'2025_crm_B2B_PAYROLL.csv').read_bytes()).hexdigest()
    enrichment_hash=sha256((ROOT/'2025_enrichment.csv').read_bytes()).hexdigest()
    events=session.execute(select(Employer.inn,o.c.scenario,o.c.contact_date,o.c.status,o.c.result_date)
        .select_from(o.join(a,a.c.import_id==o.c.import_id).join(Employer,Employer.employer_id==o.c.employer_id))
        .where(o.c.batch_id==batch_id,a.c.batch_id==batch_id,a.c.is_demo.is_(True),a.c.sha256==crm_hash)).all()
    if len(events)!=1000:
        raise ValueError('Импортируйте полный CSV банковских обращений DATA-03 в демонстрационном режиме для выбранной загрузки.')
    crm=[dict(inn=r.inn,scenario=r.scenario,contact_date=r.contact_date.isoformat(),status=r.status,
        result_date=r.result_date.isoformat() if r.result_date else '') for r in events]
    fields=('inn','scenario','contact_date','status','result_date')
    fingerprint=lambda rows: sorted(tuple(row[f] for f in fields) for row in rows)
    if fingerprint(crm)!=fingerprint(read('2025_crm_B2B_PAYROLL.csv',';')):
        raise ValueError('Сохраненные банковские события отличаются от DATA-03.')
    extra=session.execute(select(Employer.inn,e.c.registration_date,e.c.annual_income,e.c.income_year)
        .select_from(e.join(i,i.c.import_id==e.c.import_id).join(Employer,Employer.employer_id==e.c.employer_id))
        .where(i.c.batch_id==batch_id,i.c.sha256==enrichment_hash,i.c.source_snapshot_date==date(2026,7,15),
               i.c.source_code=='OTHER_DOCUMENTED')).all()
    if len(extra)!=1000 or len({r.inn for r in extra})!=1000:
        raise ValueError('Импортируйте 2025_enrichment.csv как OTHER_DOCUMENTED с датой 15.07.2026.')
    enrichment={r.inn:dict(registration_date=r.registration_date.isoformat(),annual_income=str(r.annual_income),income_year=str(r.income_year)) for r in extra}
    expected=indexed('2025_enrichment.csv')
    if enrichment.keys()!=expected.keys() or any(enrichment[k]['registration_date']!=expected[k]['registration_date'] or
        Decimal(enrichment[k]['annual_income'])!=Decimal(expected[k]['annual_income']) or enrichment[k]['income_year']!=expected[k]['income_year'] for k in enrichment):
        raise ValueError('Дополнительные сведения отличаются от DATA-03.')
    return crm,enrichment


def run_batches(scenario, inn, batch_2025, batch_2024=None,batch_2023=None, *, fitted_models=None):
    from database import engine
    if scenario not in ('B2B','PAYROLL','TRANSITIONS'):
        raise ValueError('Неизвестный сценарий.')
    with Session(engine) as session:
        datasets={2025:load_snapshot(session,batch_2025,2025)}
        if scenario=='TRANSITIONS':
            if not batch_2023 or not batch_2024 or len({batch_2023,batch_2024,batch_2025})!=3:
                raise ValueError('Выберите три разные годовые загрузки.')
            datasets.update({2023:load_snapshot(session,batch_2023,2023),2024:load_snapshot(session,batch_2024,2024)})
            crm=enrichment=None
        else:
            crm,enrichment=load_bank_inputs(session,batch_2025)
    report=run(scenario,inn,datasets=datasets,crm_rows=crm,enrichment_rows=enrichment,fitted_models=fitted_models)
    report['batch_ids']={str(y):b for y,b in [(2023,batch_2023),(2024,batch_2024),(2025,batch_2025)] if b is not None and y in datasets}
    report['data_source']='POSTGRESQL_DATA03'
    return report
