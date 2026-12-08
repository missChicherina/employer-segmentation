"""V34. Conservative, read-only audit of feature availability for CRM events.

The snapshot date is not a publication timestamp. This audit never certifies
individual features as historically available and never approves ML training.
"""
from collections import Counter
from datetime import date
from sqlalchemy import select
from sqlalchemy.orm import Session
from database import engine
from models import ImportBatch, EmployerObservation
from services.outcome_service import outcome_table, non_demo_outcome

SCENARIOS = ('B2B', 'PAYROLL')


def inspect_events(events, snapshot_date: date):
    report = {}
    for scenario in SCENARIOS:
        subset = [event for event in events if event['scenario'] == scenario]
        issues = Counter()
        examples = []
        for event in subset:
            problems = []
            contact = event['contact_date']
            result = event.get('result_date')
            if snapshot_date > contact:
                problems.append('snapshot_after_contact')
            if not event.get('region_code'):
                problems.append('region_missing')
            if not event.get('okved_code'):
                problems.append('okved_missing')
            if event.get('status') in ('WON', 'LOST'):
                if result is None or result < contact:
                    problems.append('invalid_result_date')
                if not event.get('result_document_ref'):
                    problems.append('missing_outcome_evidence')
            elif event.get('status') == 'CONTACTED':
                problems.append('outcome_pending')
            else:
                problems.append('unknown_status')
            for problem in problems:
                issues[problem] += 1
            if len(examples) < 10:
                examples.append({'outcome_id': event['outcome_id'],
                                 'contact_date': contact.isoformat(),
                                 'status': event['status'], 'issues': problems,
                                 'publication_time_verified': False})
        report[scenario] = {'events': len(subset), 'snapshot_not_after_contact':
                             sum(snapshot_date <= e['contact_date'] for e in subset),
                             'with_region': sum(bool(e.get('region_code')) for e in subset),
                             'with_okved': sum(bool(e.get('okved_code')) for e in subset),
                             'issues': dict(issues), 'examples': examples,
                             'publication_time_verified': 0,
                             'training_approved': False}
    return report


def timing_report(batch_id: int):
    if batch_id <= 0:
        raise ValueError('Укажи положительный номер загрузки.')
    with Session(engine) as session:
        batch = session.get(ImportBatch, batch_id)
        if batch is None or batch.status != 'COMPLETED':
            raise ValueError('Выбери завершенную загрузку.')
        rows = session.execute(select(
            outcome_table.c.outcome_id, outcome_table.c.scenario,
            outcome_table.c.contact_date, outcome_table.c.status,
            outcome_table.c.result_date, outcome_table.c.result_document_ref,
            EmployerObservation.region_code, EmployerObservation.okved_code,
        ).join(EmployerObservation,
            (EmployerObservation.employer_id == outcome_table.c.employer_id) &
            (EmployerObservation.batch_id == outcome_table.c.batch_id))
         .where(outcome_table.c.batch_id == batch_id, non_demo_outcome())).all()
        events = [dict(row._mapping) for row in rows]
        return {'batch_id': batch_id, 'snapshot_date': batch.snapshot_date.isoformat(),
                'total_events': len(events),
                'by_scenario': inspect_events(events, batch.snapshot_date),
                'training_approved': False,
                'note': ('Дата среза ФНС не доказывает дату публикации каждого признака. '
                         'Даже при отсутствии замечаний историческая доступность региона и ОКВЭД '
                         'не подтверждена. Обучение не запускается, исходные данные не меняются.')}
