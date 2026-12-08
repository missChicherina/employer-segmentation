"""Conservative, read-only label readiness for future B2B/payroll forecasting."""
from collections import Counter, defaultdict
from datetime import date
from sqlalchemy import select
from sqlalchemy.orm import Session
from database import engine
from models import Employer, ImportBatch
from services.outcome_service import outcome_table, non_demo_outcome

MIN_LABELED = 100
MIN_PER_CLASS = 20
MIN_MONTHS = 3


def assess_records(records, snapshot_date):
    """Calculate per-scenario diagnostics from full record set, never a UI row limit.

    Each row: (inn, scenario, contact_date, status, result_date,
    document_ref, result_document_ref).
    """
    report = {}
    for scenario in ('B2B', 'PAYROLL'):
        group = [r for r in records if r['scenario'] == scenario]
        statuses = Counter(r['status'] for r in group)
        eligible = [r for r in group if r['status'] in ('WON','LOST')
                    and r['contact_date'] >= snapshot_date
                    and r['result_date'] is not None
                    and r['contact_date'] <= r['result_date']
                    and bool(r['document_ref']) and bool(r['result_document_ref'])]
        excluded = len([r for r in group if r['status'] in ('WON','LOST')]) - len(eligible)
        repeats = Counter(r['inn'] for r in eligible)
        repeated_inns = sum(1 for count in repeats.values() if count > 1)
        # Conservative: a repeated employer must not be split between train and validation.
        unique = [r for r in eligible if repeats[r['inn']] == 1]
        wins = sum(r['status'] == 'WON' for r in unique)
        losses = sum(r['status'] == 'LOST' for r in unique)
        months = sorted({r['contact_date'].strftime('%Y-%m') for r in unique})
        reasons = []
        if len(unique) < MIN_LABELED:
            reasons.append(f'Нужно минимум {MIN_LABELED} независимых организаций с подтвержденным исходом; сейчас {len(unique)}.')
        if min(wins, losses) < MIN_PER_CLASS:
            reasons.append(f'Необходимо не менее {MIN_PER_CLASS} успехов и {MIN_PER_CLASS} отказов; сейчас {wins} и {losses}.')
        if len(months) < MIN_MONTHS:
            reasons.append(f'Нужны обращения минимум в {MIN_MONTHS} разных календарных месяцах для проверки временного разделения; сейчас {len(months)}.')
        if repeated_inns:
            reasons.append(f'Повторные обращения к {repeated_inns} организациям исключены из предварительного расчета; требуется правило группировки по ИНН.')
        # Meeting thresholds means only eligibility for manual method review, not automatic training.
        threshold_passed = len(unique) >= MIN_LABELED and min(wins, losses) >= MIN_PER_CLASS and len(months) >= MIN_MONTHS
        if threshold_passed:
            reasons.append('Количественные пороги выполнены. Перед обучением проверь происхождение меток, доступность признаков на дату обращения и временное разделение.')
        report[scenario] = {
            'contacts':len(group), 'pending':statuses['CONTACTED'],
            'confirmed_won':statuses['WON'], 'confirmed_lost':statuses['LOST'],
            'excluded_without_eligible_snapshot_or_evidence':excluded,
            'repeated_employers':repeated_inns,
            'independent_labeled':len(unique), 'independent_won':wins, 'independent_lost':losses,
            'calendar_months':len(months), 'first_month':months[0] if months else None,
            'last_month':months[-1] if months else None,
            'thresholds_met':threshold_passed,
            'training_approved':False,
            'reasons':reasons,
        }
    return report


def readiness(batch_id: int):
    if batch_id <= 0:
        raise ValueError('Нужен положительный номер загрузки.')
    with Session(engine) as session:
        batch = session.get(ImportBatch, batch_id)
        if batch is None or batch.status != 'COMPLETED':
            raise ValueError('Выбери завершенную загрузку.')
        result = session.execute(
            select(Employer.inn, outcome_table.c.scenario, outcome_table.c.contact_date,
                   outcome_table.c.status, outcome_table.c.result_date,
                   outcome_table.c.document_ref, outcome_table.c.result_document_ref)
            .join(Employer, Employer.employer_id == outcome_table.c.employer_id)
            .where(outcome_table.c.batch_id == batch_id, non_demo_outcome())
        ).all()
        rows = [dict(inn=r.inn, scenario=r.scenario, contact_date=r.contact_date,
                     status=r.status, result_date=r.result_date,
                     document_ref=r.document_ref,
                     result_document_ref=r.result_document_ref) for r in result]
        return {
            'batch_id':batch_id, 'snapshot_date':batch.snapshot_date.isoformat(),
            'by_scenario':assess_records(rows, batch.snapshot_date),
            'method_note': 'Аудит всех записей выбранной загрузки без ограничения экранного журнала в 1000 строк. Пороговые значения исследовательские и не гарантируют пригодность меток. Данные вводятся пользователем и автоматически не удостоверяются. Модели не обучаются.',
        }
