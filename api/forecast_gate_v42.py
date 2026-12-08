"""V42 integrated into the supplied V41 application. Read-only safe diagnosis.

No synthetic labels or claims of historically verified availability are created.
"""
from fastapi import APIRouter, HTTPException
from pathlib import Path
from sqlalchemy import select
from sqlalchemy.orm import Session
from database import engine
from models import Employer, EmployerObservation, ImportBatch
from services.outcome_service import outcome_table, import_audit_table, source_review_table
from services.fns_history_provenance import source_table
from services.forecast_gate_v42 import transition_candidates, transition_experiment, payroll_candidates, payroll_experiment
from services.fns_local_transition_readiness import local_transition_readiness

router = APIRouter(prefix='/api/v42', tags=['forecast-readiness-v42'])
# Consistent with /api/fns-research/summary. Never accept a path from the request.
LOCAL_FNS_DIR = Path(__file__).resolve().parents[1] / 'data' / 'historical_cohort'


def _history_rows():
    with Session(engine) as session:
        results = session.execute(
            select(Employer.inn, EmployerObservation.employee_year,
                   EmployerObservation.employee_count,
                   EmployerObservation.region_code, EmployerObservation.okved_code,
                   ImportBatch.snapshot_date, source_table.c.source_index_verified,
                   source_table.c.reporting_year.label('source_reporting_year'),
                   source_table.c.snapshot_date.label('source_snapshot_date'))
            .select_from(Employer)
            .join(EmployerObservation, EmployerObservation.employer_id == Employer.employer_id)
            .join(ImportBatch, ImportBatch.batch_id == EmployerObservation.batch_id)
            .outerjoin(source_table, source_table.c.batch_id == ImportBatch.batch_id)
            .where(ImportBatch.status == 'COMPLETED')
        ).mappings().all()
    rows=[]
    for r in results:
        row=dict(r)
        row['features_verified_prior'] = (
            r['source_index_verified'] is True
            and r['source_reporting_year'] == r['employee_year']
            and r['source_snapshot_date'] == r['snapshot_date']
        )
        rows.append(row)
    return rows


def _payroll_rows():
    """Join via employer_id, not nonexistent business_outcome.inn.

    The current schema has no audited publication time for individual features;
    consequently the adapter explicitly rejects point-in-time verification.
    """
    with Session(engine) as session:
        result = session.execute(
            select(Employer.inn, outcome_table.c.scenario, outcome_table.c.status,
                   outcome_table.c.contact_date, outcome_table.c.result_date,
                   outcome_table.c.result_document_ref, ImportBatch.snapshot_date,
                   EmployerObservation.region_code, EmployerObservation.okved_code,
                   EmployerObservation.employee_count, import_audit_table.c.is_demo,
                   source_review_table.c.decision.label('source_review'))
            .select_from(outcome_table)
            .join(Employer, Employer.employer_id == outcome_table.c.employer_id)
            .join(ImportBatch, ImportBatch.batch_id == outcome_table.c.batch_id)
            .outerjoin(EmployerObservation,
                (EmployerObservation.employer_id == outcome_table.c.employer_id) &
                (EmployerObservation.batch_id == outcome_table.c.batch_id))
            .outerjoin(import_audit_table,
                import_audit_table.c.import_id == outcome_table.c.import_id)
            .outerjoin(source_review_table,
                source_review_table.c.import_id == import_audit_table.c.import_id)
            .where(outcome_table.c.scenario == 'PAYROLL')
        ).mappings().all()
    rows=[]
    for r in result:
        d=dict(r)
        # Even if the batch was dated before the contact, actual publication
        # timestamps for individual predictors are not recorded in this DB.
        d['features_verified_prior'] = False
        rows.append(d)
    return rows, ['Нет документированной даты публикации отдельных признаков. Обучение заблокировано.']


def _without_private_examples(report: dict, list_field: str) -> dict:
    report.pop(list_field, None)
    report['split'].pop('train', None)
    report['split'].pop('test', None)
    return report


@router.get('/transition-readiness')
def transition_readiness():
    # A collected local panel is a separate, explicitly labelled research source.
    # Do not silently mix its observations with PostgreSQL snapshots.
    if (LOCAL_FNS_DIR / 'panel.csv').exists() or (LOCAL_FNS_DIR / 'provenance.json').exists():
        return local_transition_readiness(LOCAL_FNS_DIR)
    report = _without_private_examples(transition_candidates(_history_rows()), 'samples')
    report['source_type'] = 'postgresql_history'
    return report


@router.get('/transition-experiment')
def run_transition_experiment():
    # A local research CSV cannot be promoted to training data by this endpoint,
    # even if it has enough rows and its periods satisfy numeric thresholds.
    if (LOCAL_FNS_DIR / 'panel.csv').exists() or (LOCAL_FNS_DIR / 'provenance.json').exists():
        report = local_transition_readiness(LOCAL_FNS_DIR)
        raise HTTPException(status_code=409, detail={'reasons': report['split']['reasons']})
    audit=transition_candidates(_history_rows())
    if not audit['training_allowed']:
        raise HTTPException(status_code=409, detail={'reasons':audit['split']['reasons']})
    try:
        return transition_experiment(audit)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e


@router.get('/payroll-readiness')
def payroll_readiness():
    rows, limitations = _payroll_rows()
    report = _without_private_examples(payroll_candidates(rows), 'eligible_rows')
    report['source_limitations'] = limitations
    return report


@router.get('/payroll-experiment')
def run_payroll_experiment():
    rows,_=_payroll_rows()
    audit=payroll_candidates(rows)
    if not audit['training_allowed']:
        raise HTTPException(status_code=409, detail={'reasons':audit['blockers']})
    try:
        return payroll_experiment(audit)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
