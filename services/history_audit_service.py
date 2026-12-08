"""Read-only comparison of two dated employer observations, no inferred forecasts."""
from collections import Counter
from datetime import date
from sqlalchemy import select
from sqlalchemy.orm import Session

from database import engine
from models import Employer, EmployerObservation, ImportBatch


def _segment(count):
    if count is None:
        return 'MISSING_DATA'
    if count == 0:
        return 'NO_EMPLOYEES'
    if count <= 15:
        return 'S1'
    if count <= 50:
        return 'S2'
    return 'S3'


def _observation_map(session, batch_id):
    rows = session.execute(
        select(Employer.inn, Employer.name,
               EmployerObservation.employee_count,
               EmployerObservation.employee_year,
               EmployerObservation.region_code,
               EmployerObservation.okved_code,
               EmployerObservation.sme_category)
        .join(EmployerObservation, EmployerObservation.employer_id == Employer.employer_id)
        .where(EmployerObservation.batch_id == batch_id)
    ).all()
    return {
        inn: {
            'inn': inn, 'name': name, 'employee_count': count,
            'employee_year': year, 'region_code': region, 'okved_code': okved,
            'sme_category': category
        } for inn, name, count, year, region, okved, category in rows
    }


def compare_batches(earlier_id: int, later_id: int):
    if earlier_id < 1 or later_id < 1 or earlier_id == later_id:
        raise ValueError('Выбери две разные загрузки.')
    with Session(engine) as session:
        first = session.get(ImportBatch, earlier_id)
        second = session.get(ImportBatch, later_id)
        if first is None or second is None:
            raise LookupError('Одна из загрузок не найдена.')
        if first.status != 'COMPLETED' or second.status != 'COMPLETED':
            raise ValueError('Сравнивать можно только завершенные загрузки.')
        if first.snapshot_date >= second.snapshot_date:
            raise ValueError('Дата первого среза должна быть раньше даты второго. Одна дата не образует историю.')
        a = _observation_map(session, earlier_id)
        b = _observation_map(session, later_id)
        shared = sorted(a.keys() & b.keys())
        only_a = len(a.keys() - b.keys())
        only_b = len(b.keys() - a.keys())
        newer_year = []
        same_year = []
        other = []
        transitions = Counter()
        samples = []
        for inn in shared:
            old, new = a[inn], b[inn]
            oy, ny = old['employee_year'], new['employee_year']
            oc, nc = old['employee_count'], new['employee_count']
            if oy is not None and ny is not None and oc is not None and nc is not None and ny > oy:
                newer_year.append(inn)
                old_class, new_class = _segment(oc), _segment(nc)
                transitions[(old_class, new_class)] += 1
                if len(samples) < 25:
                    samples.append({
                        'inn': inn, 'name': new['name'],
                        'old_year': oy, 'new_year': ny,
                        'old_count': oc, 'new_count': nc,
                        'old_segment': old_class, 'new_segment': new_class,
                        'delta_employees': nc - oc,
                    })
            elif oy is not None and oy == ny and oc is not None and nc is not None:
                same_year.append(inn)
            else:
                other.append(inn)
        categories = ['NO_EMPLOYEES', 'S1', 'S2', 'S3']
        return {
            'earlier': {'batch_id': first.batch_id, 'source_name': first.source_name,
                        'snapshot_date': first.snapshot_date.isoformat(), 'total': len(a)},
            'later': {'batch_id': second.batch_id, 'source_name': second.source_name,
                      'snapshot_date': second.snapshot_date.isoformat(), 'total': len(b)},
            'matched_inn': len(shared), 'only_earlier': only_a, 'only_later': only_b,
            'paired_different_employee_year': len(newer_year),
            'paired_same_employee_year': len(same_year),
            'paired_without_comparable_employee_year': len(other),
            'transitions': [
                {'from': label, 'counts': {n: transitions.get((label, n), 0) for n in categories}}
                for label in categories
            ],
            'transition_labels': categories,
            'examples': samples,
            'sufficient_for_future_prediction': False,
            'note': (
                'Сопоставление по ИНН не гарантирует сопоставимости выборок. '
                'Переходы рассчитаны только по организациям с численностью за разные отчетные годы. '
                'Повторные публикации численности за один год не считаются изменением во времени. '
                'Для прогнозирования требуется больше периодов, достаточное число наблюдений и временная проверка.'
            ),
        }


def source_catalog():
    """Static verified source directory. Not a promise of API integrations."""
    return {'sources': [
        {'code': 'FNS_SME', 'title': 'Единый реестр субъектов МСП',
         'url': 'https://www.nalog.gov.ru/opendata/7707329152-rsmp/',
         'status': 'Импорт ограниченной выборки реализован в № 19',
         'data': 'ИНН, ОКВЭД, категория МСП, сведения о численности, если опубликованы',
         'caveat': 'Не содержит подтвержденных исходов B2B и зарплатных проектов.'},
        {'code': 'FNS_SUPPORT', 'title': 'Реестр МСП, получавших поддержку',
         'url': 'https://www.nalog.gov.ru/opendata/7707329152-rsmppp/',
         'status': 'Источник найден, интеграция не реализована',
         'data': 'Публикуемые записи о поддержке получателей',
         'caveat': 'Не трактовать получение поддержки как банковскую сделку.'},
        {'code': 'EGRUL', 'title': 'ЕГРЮЛ, открытые сведения',
         'url': 'https://www.nalog.gov.ru/rn77/service/egrip2/access_order/',
         'status': 'Порядок доступа требуется проверить перед интеграцией',
         'data': 'Регистрационные сведения юридических лиц в пределах открытого доступа',
         'caveat': 'Дата включения в реестр МСП не равна дате госрегистрации.'},
        {'code': 'GIR_BO', 'title': 'ГИР бухгалтерской отчетности',
         'url': 'https://bo.nalog.gov.ru/',
         'status': 'Проверить условия и доступность сведений для конкретных компаний',
         'data': 'Доступная бухгалтерская отчетность организаций',
         'caveat': 'Не все организации и периоды доступны; необходимы условия API.'},
        {'code': 'ROSSTAT', 'title': 'Открытые данные Росстата',
         'url': 'https://rosstat.gov.ru/opendata/',
         'status': 'Каталог подтвержден, конкретный набор для связывания не выбран',
         'data': 'Публикуемые официальные наборы статистических данных',
         'caveat': 'Не предполагать наличие данных по каждому ИНН.'},
    ]}


# V41. Historical employer profile across completed FNS snapshots.
def employer_timeline(inn: str):
    """Observed published headcounts only; never infer missing years or predict."""
    if len(inn) != 10 or not inn.isascii() or not inn.isdigit():
        raise ValueError('ИНН юридического лица должен содержать 10 цифр.')
    with Session(engine) as session:
        employer = session.scalar(select(Employer).where(Employer.inn == inn))
        if employer is None:
            raise LookupError('Работодатель с таким ИНН не найден.')
        rows = session.execute(
            select(ImportBatch.batch_id, ImportBatch.source_name, ImportBatch.snapshot_date,
                   EmployerObservation.employee_year, EmployerObservation.employee_count,
                   EmployerObservation.region_code, EmployerObservation.okved_code,
                   EmployerObservation.sme_category)
            .join(EmployerObservation, EmployerObservation.batch_id == ImportBatch.batch_id)
            .where(EmployerObservation.employer_id == employer.employer_id,
                   ImportBatch.status == 'COMPLETED')
            .order_by(ImportBatch.snapshot_date, ImportBatch.batch_id)
        ).all()
    snapshots = [dict(batch_id=bid, source_name=source,
                      snapshot_date=snap.isoformat(), employee_year=year,
                      employee_count=count, segment=_segment(count),
                      region_code=region, okved_code=okved, sme_category=category)
                 for bid, source, snap, year, count, region, okved, category in rows]
    # The same reporting year may appear in several different FNS publications.
    # If their values disagree, do not choose a convenient number silently.
    by_year = {}
    for item in snapshots:
        year, count = item['employee_year'], item['employee_count']
        if year is not None and count is not None:
            by_year.setdefault(int(year), []).append(item)
    years = []
    for year in sorted(by_year):
        observations = by_year[year]
        unique_counts = sorted(set(item['employee_count'] for item in observations))
        conflict = len(unique_counts) > 1
        representative = observations[-1]
        years.append({'employee_year': year, 'employee_count': None if conflict else unique_counts[0],
                      'segment': None if conflict else _segment(unique_counts[0]),
                      'publications': len(observations), 'conflict': conflict,
                      'batch_ids': [item['batch_id'] for item in observations],
                      'last_snapshot_date': representative['snapshot_date']})
    transitions = []
    # Only adjacent observed valid reporting years. Gaps are shown, not filled.
    reliable = [item for item in years if not item['conflict']]
    for before, after in zip(reliable, reliable[1:]):
        transitions.append({'from_year': before['employee_year'], 'to_year': after['employee_year'],
                            'from_count': before['employee_count'], 'to_count': after['employee_count'],
                            'delta': after['employee_count']-before['employee_count'],
                            'from_segment': before['segment'], 'to_segment': after['segment'],
                            'gap_years': after['employee_year']-before['employee_year'],
                            'consecutive_years': after['employee_year']-before['employee_year'] == 1})
    return {'inn': employer.inn, 'name': employer.name,
            'snapshots': snapshots, 'reporting_years': years, 'transitions': transitions,
            'snapshot_count': len(snapshots), 'distinct_year_count': len(years),
            'conflicting_year_count': sum(bool(y['conflict']) for y in years),
            'prediction_ready': False,
            'note': ('Показаны опубликованные сведения из завершенных загрузок. '
                     'Несколько срезов за один отчетный год не считаются ростом. '
                     'Противоречивые значения одного года исключены из сравнения. '
                     'История одного работодателя не дает основания для прогноза.')}
