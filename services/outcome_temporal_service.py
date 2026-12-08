"""V30: conservative temporal holdout feasibility, without fitting any model."""
from collections import Counter
from datetime import date
from sqlalchemy import select
from sqlalchemy.orm import Session
from database import engine
from models import Employer, ImportBatch
from services.outcome_service import outcome_table, non_demo_outcome

MIN_TRAIN = 60
MIN_TEST = 20
MIN_CLASS_TRAIN = 10
MIN_CLASS_TEST = 5


def audit_timeline(records, snapshot_date: date):
    """Partition by contact calendar month. This is an audit, NOT independent validation."""
    answer = {}
    for scenario in ('B2B', 'PAYROLL'):
        group = [r for r in records if r['scenario'] == scenario]
        reasons = Counter()
        eligible = []
        for r in group:
            if r['status'] == 'CONTACTED':
                reasons['pending'] += 1; continue
            if r['status'] not in ('WON', 'LOST'):
                reasons['unknown_status'] += 1; continue
            if r['contact_date'] < snapshot_date:
                reasons['snapshot_after_contact'] += 1; continue
            if not r.get('document_ref') or not r.get('result_document_ref'):
                reasons['missing_documents'] += 1; continue
            if r['result_date'] is None or r['result_date'] < r['contact_date']:
                reasons['invalid_result_date'] += 1; continue
            eligible.append(r)
        duplicates = Counter(r['inn'] for r in eligible)
        repeated = {inn for inn, count in duplicates.items() if count > 1}
        independent = [r for r in eligible if r['inn'] not in repeated]
        reasons['duplicate_employer_rows'] = len(eligible) - len(independent)
        months = sorted({r['contact_date'].strftime('%Y-%m') for r in independent})
        cutoff = months[-1] if len(months) >= 2 else None
        train = [r for r in independent if cutoff and r['contact_date'].strftime('%Y-%m') < cutoff]
        test = [r for r in independent if cutoff and r['contact_date'].strftime('%Y-%m') == cutoff]
        # An outcome learned after test contacts start cannot be a training label.
        if test:
            first_test_contact = min(r['contact_date'] for r in test)
            late_training = [r for r in train if r['result_date'] >= first_test_contact]
            reasons['train_result_not_known_before_test'] = len(late_training)
            train = [r for r in train if r['result_date'] < first_test_contact]
        def summarize(rows):
            counts = Counter(r['status'] for r in rows)
            return dict(count=len(rows), won=counts['WON'], lost=counts['LOST'])
        a, b = summarize(train), summarize(test)
        checks = {
            'at_least_three_months':len(months) >= 3,
            'train_size':a['count'] >= MIN_TRAIN,
            'test_size':b['count'] >= MIN_TEST,
            'train_both_classes':min(a['won'],a['lost']) >= MIN_CLASS_TRAIN,
            'test_both_classes':min(b['won'],b['lost']) >= MIN_CLASS_TEST,
        }
        answer[scenario] = dict(
            contacts=len(group), eligible_before_repeat_filter=len(eligible),
            unique_employers=len(independent), excluded=dict(reasons),
            months=len(months), cutoff_test_month=cutoff,
            train=a, test=b, checks=checks,
            preliminary_split_possible=all(checks.values()), training_approved=False,
            note=('Проверка последнего календарного месяца как отложенного периода. '
                  'Модель не обучалась. Доступность признаков на дату обращения, '
                  'подлинность меток и полноту истории нужно проверять отдельно.'),
        )
    return answer


def temporal_report(batch_id: int):
    if batch_id <= 0:
        raise ValueError('Номер загрузки должен быть положительным.')
    with Session(engine) as session:
        batch = session.get(ImportBatch, batch_id)
        if batch is None or batch.status != 'COMPLETED':
            raise ValueError('Выбери завершенную загрузку.')
        rows = session.execute(select(
            Employer.inn, outcome_table.c.scenario, outcome_table.c.contact_date,
            outcome_table.c.status, outcome_table.c.result_date,
            outcome_table.c.document_ref, outcome_table.c.result_document_ref,
        ).join(Employer, Employer.employer_id == outcome_table.c.employer_id)
         .where(outcome_table.c.batch_id == batch_id, non_demo_outcome())).all()
        records=[dict(inn=r.inn,scenario=r.scenario,contact_date=r.contact_date,
                      status=r.status,result_date=r.result_date,
                      document_ref=r.document_ref,result_document_ref=r.result_document_ref) for r in rows]
        return dict(batch_id=batch_id, snapshot_date=batch.snapshot_date.isoformat(),
                    by_scenario=audit_timeline(records,batch.snapshot_date),
                    note='Только аудит временного разбиения. Данные журнала не меняются, прогноз и обучение отсутствуют.')
