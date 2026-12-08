"""V31: read-only feature/label preparation for documented business outcomes.

No training or export. Snapshot metadata alone does not prove publication-time
availability; all output is a candidate dataset subject to source verification.
"""
from collections import Counter
from datetime import date
from sqlalchemy import select
from sqlalchemy.orm import Session
from database import engine
from models import Employer, EmployerObservation, ImportBatch
from services.outcome_service import outcome_table, non_demo_outcome

SCENARIOS = ('B2B', 'PAYROLL')


def prepare_rows(rows, snapshot_date: date):
    """Derive a conservative, employer-disjoint temporal candidate split.

    Input observations are selected from the SAME import batch as outcomes.
    Results are never regarded as approved training data automatically.
    """
    reports = {}
    for scenario in SCENARIOS:
        source = [r for r in rows if r['scenario'] == scenario]
        reasons = Counter()
        eligible = []
        for r in source:
            if r['status'] == 'CONTACTED':
                reasons['awaiting_result'] += 1; continue
            if r['status'] not in ('WON', 'LOST'):
                reasons['unrecognized_status'] += 1; continue
            if r['contact_date'] < snapshot_date:
                reasons['snapshot_after_contact'] += 1; continue
            if not r.get('document_ref') or not r.get('result_document_ref'):
                reasons['missing_evidence'] += 1; continue
            when = r.get('result_date')
            if when is None or when < r['contact_date']:
                reasons['invalid_result_date'] += 1; continue
            if not r.get('region_code') or not r.get('okved_code'):
                reasons['missing_features'] += 1; continue
            eligible.append(r)
        counts = Counter(r['inn'] for r in eligible)
        duplicates = {inn for inn, count in counts.items() if count > 1}
        clean = [r for r in eligible if r['inn'] not in duplicates]
        reasons['excluded_duplicate_rows'] = len(eligible) - len(clean)
        months = sorted({r['contact_date'].strftime('%Y-%m') for r in clean})
        test_month = months[-1] if len(months) >= 2 else None
        train = [r for r in clean if test_month and r['contact_date'].strftime('%Y-%m') < test_month]
        test = [r for r in clean if test_month and r['contact_date'].strftime('%Y-%m') == test_month]
        if test:
            first_test = min(r['contact_date'] for r in test)
            late = [r for r in train if r['result_date'] >= first_test]
            reasons['training_label_not_known_by_test_start'] = len(late)
            train = [r for r in train if r['result_date'] < first_test]
        def summary(items):
            c = Counter(r['status'] for r in items)
            return {'count': len(items), 'won': c['WON'], 'lost': c['LOST']}
        train_summary, test_summary = summary(train), summary(test)
        checks = {
            'three_months': len(months) >= 3,
            'train_at_least_60': train_summary['count'] >= 60,
            'test_at_least_20': test_summary['count'] >= 20,
            'train_both_classes_at_least_10': min(train_summary['won'], train_summary['lost']) >= 10,
            'test_both_classes_at_least_5': min(test_summary['won'], test_summary['lost']) >= 5,
        }
        def safe_preview(items):
            return [{'inn':r['inn'], 'contact_date':r['contact_date'].isoformat(),
                     'label': 1 if r['status']=='WON' else 0,
                     'region_code':r['region_code'], 'okved_code':r['okved_code'],
                     'snapshot_date':snapshot_date.isoformat()} for r in items[:10]]
        reports[scenario] = {
            'contacts':len(source), 'qualified_unique':len(clean),
            'excluded':dict(reasons), 'calendar_months':len(months),
            'test_month':test_month, 'train':train_summary, 'test':test_summary,
            'checks':checks,'thresholds_met':all(checks.values()),
            'train_preview':safe_preview(train), 'test_preview':safe_preview(test),
            'training_approved':False,
        }
    return reports


def dataset_report(batch_id: int):
    if batch_id <= 0:
        raise ValueError('Номер загрузки должен быть положительным.')
    with Session(engine) as session:
        batch = session.get(ImportBatch, batch_id)
        if batch is None or batch.status != 'COMPLETED':
            raise ValueError('Выбери завершенную загрузку ФНС.')
        rows = session.execute(select(
            Employer.inn, outcome_table.c.scenario, outcome_table.c.contact_date,
            outcome_table.c.status, outcome_table.c.result_date,
            outcome_table.c.document_ref, outcome_table.c.result_document_ref,
            EmployerObservation.region_code, EmployerObservation.okved_code,
        ).join(Employer, Employer.employer_id == outcome_table.c.employer_id)
         .join(EmployerObservation,
               (EmployerObservation.employer_id == outcome_table.c.employer_id) &
               (EmployerObservation.batch_id == outcome_table.c.batch_id))
         .where(outcome_table.c.batch_id == batch_id, non_demo_outcome())).all()
        raw=[dict(inn=r.inn, scenario=r.scenario, contact_date=r.contact_date,
                  status=r.status, result_date=r.result_date,
                  document_ref=r.document_ref, result_document_ref=r.result_document_ref,
                  region_code=r.region_code, okved_code=r.okved_code) for r in rows]
        return {
            'batch_id':batch_id, 'snapshot_date':batch.snapshot_date.isoformat(),
            'by_scenario':prepare_rows(raw, batch.snapshot_date),
            'candidate_features':['region_code','okved_code'],
            'note':('Только предварительная обучающая выборка и примеры первых 10 записей. '
                    'Модель не обучалась и данные не изменялись. Дата среза не гарантирует, '
                    'что признаки были опубликованы до обращения. Подлинность меток и '
                    'момент доступности признаков необходимо подтвердить отдельно.'),
        }
