"""Research-only outlier screening from observed positive headcount, without data mutation.

Isolation Forest is fitted on a single log1p(headcount) feature. A fixed fraction
of lowest scores is reported as *candidates*, never as errors, fraud, or risk.
"""
from math import ceil, isfinite, log1p
from sqlalchemy import select
from sqlalchemy.orm import Session
from sklearn.ensemble import IsolationForest
from database import engine
from models import Employer, EmployerObservation, ImportBatch

MIN_SAMPLES = 30
RANDOM_STATE = 42
FRACTION = 0.05
MAX_REPORTED = 100


def screen_observations(rows, *, batch_id=0, snapshot_date=None):
    """Pure in-memory part, with deterministic tie handling, for repeatable tests."""
    positives = []
    unavailable = 0
    zero = 0
    for row in rows:
        count = row['employee_count']
        if count is None:
            unavailable += 1
        elif count == 0:
            zero += 1
        elif isinstance(count, int) and count > 0:
            positives.append(row)
        else:
            raise ValueError('Некорректная численность в исходной загрузке.')
    if len(positives) < MIN_SAMPLES:
        raise ValueError(f'Для анализа требуется не менее {MIN_SAMPLES} организаций с положительной численностью. Найдено {len(positives)}.')
    positives.sort(key=lambda x: (x['employee_count'], x['inn'], x['observation_id']))
    values = [r['employee_count'] for r in positives]
    features = [[log1p(c)] for c in values]
    model = IsolationForest(n_estimators=150, contamination='auto', random_state=RANDOM_STATE)
    model.fit(features)
    scores = model.score_samples(features)
    # Only a fixed number is selected, avoiding unstable threshold ties.
    flagged_count = max(1, ceil(FRACTION * len(positives)))
    ranking = sorted(range(len(positives)), key=lambda i: (float(scores[i]), positives[i]['observation_id']))
    median = values[len(values)//2] if len(values)%2 else (values[len(values)//2-1]+values[len(values)//2])/2
    items = []
    for position, idx in enumerate(ranking[:min(flagged_count, MAX_REPORTED)], 1):
        r = positives[idx]
        count = r['employee_count']
        relation = ('выше медианы' if count > median else 'ниже медианы' if count < median else 'на уровне медианы')
        items.append({
            'position': position,
            'observation_id': r['observation_id'], 'inn': r['inn'], 'name': r['name'],
            'employee_count': count, 'region_code': r['region_code'], 'okved_code': r['okved_code'],
            'outlier_score': round(float(-scores[idx]), 6),
            'explanation': f'{count} сотрудников, {relation} выборки ({median:g} чел.). Ранжирование рассчитано Isolation Forest по log1p(численности).',
        })
    return {
        'batch_id': batch_id, 'snapshot_date': snapshot_date,
        'total_observations': len(rows), 'eligible_count': len(positives),
        'missing_count': unavailable, 'zero_count': zero,
        'median_headcount': median, 'min_headcount': values[0], 'max_headcount': values[-1],
        'selected_count': flagged_count, 'shown_count': len(items),
        'algorithm': 'IsolationForest', 'random_state': RANDOM_STATE, 'feature': 'log1p(employee_count)',
        'selected_fraction': FRACTION, 'items': items,
        'note': ('Метод выявляет наиболее необычные значения известной численности внутри выбранной загрузки. '
                 'Регион и ОКВЭД приведены справочно и не участвуют в обучении. '
                 'Показатель необычности является относительной оценкой модели, а не вероятностью ошибки, мошенничества или сделки. '
                 'Данные не меняются. Для организаций без численности этот метод неприменим.'),
    }


def find_anomalies(batch_id: int):
    if batch_id <= 0:
        raise ValueError('Некорректный идентификатор загрузки.')
    with Session(engine) as session:
        batch = session.get(ImportBatch, batch_id)
        if batch is None:
            raise LookupError('Загрузка не найдена.')
        if batch.status != 'COMPLETED':
            raise ValueError('Анализ доступен только для завершенной загрузки.')
        result = session.execute(select(
            EmployerObservation.observation_id, Employer.inn, Employer.name,
            EmployerObservation.employee_count, EmployerObservation.region_code, EmployerObservation.okved_code,
        ).join(Employer, Employer.employer_id == EmployerObservation.employer_id)
         .where(EmployerObservation.batch_id == batch_id)).all()
    rows = [dict(observation_id=int(oid), inn=inn, name=name,
                 employee_count=int(count) if count is not None else None,
                 region_code=region, okved_code=okved)
            for oid, inn, name, count, region, okved in result]
    return screen_observations(rows, batch_id=batch_id, snapshot_date=batch.snapshot_date.isoformat())
