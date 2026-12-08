"""Read-only audit and paired experiment on documented, time-eligible enrichment.

The model never uses employee_count or SME category as predictors.
"""
from collections import Counter, defaultdict
from datetime import date
from math import log1p
import re

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session
from sklearn.compose import ColumnTransformer
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import f1_score, balanced_accuracy_score, recall_score
from sklearn.model_selection import StratifiedKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from database import engine
from models import Employer, EmployerObservation, ImportBatch
from services.enrichment_service import imports_table, records_table

LABELS = ('S1', 'S2', 'S3')
MIN_TOTAL = 60
MIN_CLASS = 8


def _band(count):
    return 'S1' if count <= 15 else 'S2' if count <= 50 else 'S3'


def _okved(code):
    match = re.match(r'^\d{2}', str(code or ''))
    return match.group() if match else 'НЕ_УКАЗАН'


def _name(name):
    name = re.sub(r'ОБЩЕСТВО С ОГРАНИЧЕННОЙ ОТВЕТСТВЕННОСТЬЮ|ЗАКРЫТОЕ АКЦИОНЕРНОЕ ОБЩЕСТВО|АКЦИОНЕРНОЕ ОБЩЕСТВО', ' ', str(name or '').upper())
    return re.sub(r'\s+', ' ', name).strip() or 'НЕ_УКАЗАН'


def _read(session, batch_id):
    batch = session.get(ImportBatch, batch_id)
    if batch is None or batch.status != 'COMPLETED':
        raise ValueError('Выбери завершенную загрузку работодателей.')
    observations = session.execute(select(EmployerObservation.employer_id,
        EmployerObservation.employee_count, EmployerObservation.region_code,
        EmployerObservation.okved_code, Employer.name)
        .join(Employer, Employer.employer_id == EmployerObservation.employer_id)
        .where(EmployerObservation.batch_id == batch_id)
        .order_by(EmployerObservation.observation_id)).all()
    enriched = session.execute(select(
        records_table.c.employer_id, records_table.c.registration_date,
        records_table.c.annual_income, records_table.c.income_year,
        imports_table.c.source_snapshot_date, imports_table.c.import_id,
        imports_table.c.source_code)
        .join(imports_table, imports_table.c.import_id == records_table.c.import_id)
        .where(imports_table.c.batch_id == batch_id)
        .order_by(imports_table.c.source_snapshot_date.desc(), imports_table.c.import_id.desc())).all()
    # Resolve each reporting period independently. Conflicting amounts for the
    # latest eligible year are withheld, never replaced with an older amount.
    values = defaultdict(dict)
    rejected_late = set()
    conflicts = set()
    registrations = defaultdict(set)
    incomes = defaultdict(lambda: defaultdict(set))
    for employer_id, registered, income, income_year, source_date, import_id, source_code in enriched:
        eid = int(employer_id)
        if source_date > batch.snapshot_date:
            rejected_late.add(eid)
            continue
        if registered is not None and registered <= source_date:
            registrations[eid].add(registered)
        if income is not None and income_year is not None and int(income_year) < min(batch.snapshot_date.year, source_date.year):
            incomes[eid][int(income_year)].add(income)
    for eid, dates in registrations.items():
        if len(dates) == 1:
            values[eid]['registration_date'] = next(iter(dates))
        else:
            conflicts.add((eid, 'registration_date'))
    for eid, years in incomes.items():
        latest = max(years)
        for year, amounts in years.items():
            if len(amounts) > 1:
                conflicts.add((eid, f'income:{year}'))
        if len(years[latest]) == 1:
            values[eid]['income'] = (next(iter(years[latest])), latest)
    return batch, observations, values, rejected_late, conflicts, len(enriched)


def _data(batch_id):
    if batch_id < 1:
        raise ValueError('Некорректная загрузка.')
    with Session(engine) as session:
        batch, observations, enrichment, late, conflicts, total_records = _read(session, batch_id)
    positive = [row for row in observations if row.employee_count is not None and row.employee_count > 0]
    by_class = dict(Counter(_band(row.employee_count) for row in positive))
    registrations = sum('registration_date' in enrichment[int(row.employer_id)] for row in positive)
    incomes = sum('income' in enrichment[int(row.employer_id)] for row in positive)
    candidates = [row for row in positive if ('registration_date' in enrichment[int(row.employer_id)] and 'income' in enrichment[int(row.employer_id)])]
    eligible_classes = dict(Counter(_band(row.employee_count) for row in candidates))
    enough = len(candidates) >= MIN_TOTAL and all(eligible_classes.get(label, 0) >= MIN_CLASS for label in LABELS)
    # A documented file still requires source verification by the person operating the application.
    report = {
        'batch_id': batch_id, 'snapshot_date': batch.snapshot_date.isoformat(),
        'total_employers': len(observations), 'positive_count': len(positive),
        'source_records': total_records, 'eligible_registration': registrations,
        'eligible_income': incomes, 'paired_records': len(candidates),
        'positive_class_counts': {label: by_class.get(label, 0) for label in LABELS},
        'paired_class_counts': {label: eligible_classes.get(label, 0) for label in LABELS},
        'excluded_later_source_organizations': len(late), 'conflicting_fields': len(conflicts),
        'ready': enough,
        'readiness_note': ('Достаточно наблюдений для диагностического сравнения на общей подвыборке.'
            if enough else f'Для сравнения нужно не менее {MIN_TOTAL} организаций с обоими признаками и не менее {MIN_CLASS} организаций каждого класса S1/S2/S3.'),
        'limitations': 'Файлы загружены пользователем, их происхождение не проверено системой. Доход допускается только за прошлый отчетный год. Сравнение на той же выборке не является независимой проверкой качества.',
    }
    return report, candidates, enrichment, batch.snapshot_date


def readiness(batch_id):
    return _data(batch_id)[0]


def _pipeline(enriched):
    transformers = [
        ('categories', OneHotEncoder(handle_unknown='ignore'), [0, 1]),
        ('name', TfidfVectorizer(analyzer='char', ngram_range=(3, 4), min_df=2, max_features=2000), 2),
    ]
    if enriched:
        transformers.append(('numeric', StandardScaler(), [3, 4]))
    return Pipeline([('features', ColumnTransformer(transformers)),
                     ('model', LogisticRegression(class_weight='balanced', max_iter=1200, random_state=42))])


def compare(batch_id):
    report, candidates, values, snapshot_date = _data(batch_id)
    if not report['ready']:
        raise ValueError(report['readiness_note'])
    X = []
    y = []
    for row in candidates:
        reg = values[int(row.employer_id)]['registration_date']
        income, year = values[int(row.employer_id)]['income']
        age = max(0.0, (snapshot_date - reg).days / 365.25)
        X.append([str(row.region_code or 'НЕ_УКАЗАН'), _okved(row.okved_code),
                  _name(row.name), age, log1p(float(income))])
        y.append(_band(row.employee_count))
    X = np.asarray(X, dtype=object)
    y = np.asarray(y)
    cv = StratifiedKFold(n_splits=3, shuffle=True, random_state=42)
    models = {'baseline': _pipeline(False), 'enriched': _pipeline(True)}
    outcomes = {key: [] for key in models}
    for train, test in cv.split(X, y):
        for key, model in models.items():
            model.fit(X[train], y[train])
            pred = model.predict(X[test])
            outcomes[key].append({
                'macro_f1': float(f1_score(y[test], pred, labels=LABELS, average='macro', zero_division=0)),
                'balanced_accuracy': float(balanced_accuracy_score(y[test], pred)),
                'recall_s2': float(recall_score(y[test], pred, labels=['S2'], average='macro', zero_division=0)),
                'recall_s3': float(recall_score(y[test], pred, labels=['S3'], average='macro', zero_division=0)),
            })
    summary = {}
    for key, rows in outcomes.items():
        summary[key] = {metric: round(float(np.mean([row[metric] for row in rows])), 6)
                        for metric in rows[0]}
        summary[key]['macro_f1_std'] = round(float(np.std([row['macro_f1'] for row in rows])), 6)
    return {'readiness': report, 'folds': 3, 'sample_size': len(candidates),
            'models': summary, 'macro_f1_difference': round(summary['enriched']['macro_f1'] - summary['baseline']['macro_f1'], 6),
            'note': 'Обе модели обучены и проверены на одинаковых трех стратифицированных разбиениях одной подвыборки. Разность оценок не доказывает улучшение на новых организациях. Для DATA-03 доход моделировался с зависимостью от базовой численности за 2024 год: улучшение на этом наборе может отражать конструкцию генератора, а не прогностическую ценность дохода. Ни одна модель не сохранена и не изменяет текущие прогнозы.'}
