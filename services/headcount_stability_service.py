"""Repeated, paired holdout diagnostics for already fixed classifiers.

This is exploratory robustness analysis, NOT independent external validation or
model selection. Every preprocessing step is fitted inside the training split.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from io import BytesIO

import joblib
import numpy as np
from sklearn.base import clone
from sklearn.model_selection import train_test_split
from sqlalchemy import select
from sqlalchemy.orm import Session

from database import engine
from models import Employer, EmployerObservation, ImportBatch
from services.headcount_prediction_service import (
    CLASSES, ClassifierRun, _candidates, _features, _label, _metrics,
)

PROTOCOL = 'headcount_stability_repeated_holdout_v1'
SEEDS = (11, 23, 42, 71, 101)
MODEL_NAMES = ('dummy', 'random_forest', 'logreg_name_text')


def evaluate_stability(records, seeds=SEEDS):
    """records: observation_id, positive employee_count, region, OKVED, name."""
    positive = [r for r in records if r[1] is not None and r[1] > 0]
    if len({int(r[0]) for r in positive}) != len(positive):
        raise ValueError('Повторяющиеся идентификаторы наблюдений.')
    if not all(len(r) >= 5 and str(r[4] or '').strip() for r in positive):
        raise ValueError('Для сравнения требуется название каждой организации.')
    y = np.asarray([_label(r[1]) for r in positive])
    counts = Counter(y)
    if any(counts.get(label, 0) < 8 for label in CLASSES):
        raise ValueError('Требуется не менее восьми организаций каждого класса.')
    X = np.asarray([_features(r[2], r[3], r[4]) for r in positive], dtype=object)
    ids = np.asarray([int(r[0]) for r in positive])
    if len(set(seeds)) != len(seeds) or not seeds:
        raise ValueError('Случайные состояния должны быть неповторяющимися.')
    candidates = _candidates(has_names=True)
    rows = []
    representative_model = None
    for seed in seeds:
        x_train, x_test, y_train, y_test, id_train, id_test = train_test_split(
            X, y, ids, test_size=0.2, random_state=int(seed), stratify=y)
        if set(id_train) & set(id_test):
            raise AssertionError('Пересечение обучающей и тестовой выборок.')
        for model_name in MODEL_NAMES:
            # The same fixed candidate configuration is used on every split.
            # This method never selects a candidate by holdout performance.
            model = clone(candidates[model_name])
            model.fit(x_train, y_train)
            train = _metrics(y_train, model.predict(x_train))
            test = _metrics(y_test, model.predict(x_test))
            rows.append({
                'seed': int(seed), 'model': model_name,
                'train_n': len(y_train), 'test_n': len(y_test),
                'train_macro_f1': train['macro_f1'],
                'test_macro_f1': test['macro_f1'],
                'test_balanced_accuracy': test['balanced_accuracy'],
                'test_accuracy': test['accuracy'],
                'recall_s2': test['recall_by_class']['S2'],
                'recall_s3': test['recall_by_class']['S3'],
                'test_s2_n': test['actual_counts'].get('S2', 0),
                'test_s3_n': test['actual_counts'].get('S3', 0),
            })
            if int(seed) == 42 and model_name == 'logreg_name_text':
                representative_model = model
    summary = []
    for model_name in MODEL_NAMES:
        items = [r for r in rows if r['model'] == model_name]
        series = np.array([r['test_macro_f1'] for r in items], dtype=float)
        summary.append({
            'model': model_name, 'runs': len(items),
            'test_macro_f1_mean': round(float(series.mean()), 6),
            'test_macro_f1_std': round(float(series.std()), 6),
            'test_macro_f1_min': round(float(series.min()), 6),
            'test_macro_f1_max': round(float(series.max()), 6),
            'train_macro_f1_mean': round(float(np.mean([r['train_macro_f1'] for r in items])), 6),
            'balanced_accuracy_mean': round(float(np.mean([r['test_balanced_accuracy'] for r in items])), 6),
            'recall_s2_mean': round(float(np.mean([r['recall_s2'] for r in items])), 6),
            'recall_s3_mean': round(float(np.mean([r['recall_s3'] for r in items])), 6),
            's2_detected_runs': sum(r['recall_s2'] > 0 for r in items),
            's3_detected_runs': sum(r['recall_s3'] > 0 for r in items),
        })
    # Paired comparison: the two models have exactly the same test observations
    # for a given seed. This is not a statistical significance claim.
    paired = []
    for seed in seeds:
        by_model = {r['model']: r for r in rows if r['seed'] == int(seed)}
        paired.append({'seed': int(seed), 'macro_f1_difference_logreg_minus_rf': round(
            by_model['logreg_name_text']['test_macro_f1'] - by_model['random_forest']['test_macro_f1'], 6)})
    result = {
        'protocol': PROTOCOL, 'source_count': len(records),
        'eligible_count': len(positive), 'class_counts': dict(sorted(counts.items())),
        'seeds': [int(s) for s in seeds], 'test_fraction': 0.2,
        'models': list(MODEL_NAMES), 'summary': summary, 'per_split': rows,
        'paired_comparison': paired, 'metric_note': 'Стандартное отклонение популяционное (ddof=0).',
        'limitations': (
            'Повторные разделения одной выборки пересекаются и не образуют независимую внешнюю проверку. '
            'Конфигурации моделей зафиксированы до этого исследования. '
            'Отложенная часть прошлых экспериментов уже была изучена. '
            'Доли обнаружения S2 и S3 рассчитаны по малым числам наблюдений.'),
    }
    stream = BytesIO()
    joblib.dump({'protocol': PROTOCOL, 'seed': 42, 'model': representative_model}, stream)
    return result, stream.getvalue()


def run_stability(batch_id: int):
    if batch_id < 1:
        raise ValueError('Некорректная загрузка.')
    with Session(engine) as session, session.begin():
        batch = session.get(ImportBatch, batch_id)
        if batch is None:
            raise LookupError('Загрузка не найдена.')
        if batch.status != 'COMPLETED':
            raise ValueError('Загрузка должна быть завершена.')
        rows = session.execute(select(EmployerObservation, Employer.name).join(
            Employer, Employer.employer_id == EmployerObservation.employer_id).where(
            EmployerObservation.batch_id == batch_id).order_by(EmployerObservation.observation_id)).all()
        records = [(r.observation_id, r.employee_count, r.region_code, r.okved_code, name) for r, name in rows]
        metadata, blob = evaluate_stability(records)
        metadata['source_batch_id'] = batch_id
        record = ClassifierRun(batch_id=batch_id, parameters_json=metadata, model_data=blob,
                               created_at=datetime.now(timezone.utc))
        session.add(record)
        session.flush()
        return {'run_id': record.run_id, 'batch_id': batch_id, **metadata}


def read_stability(run_id: int):
    with Session(engine) as session:
        record = session.get(ClassifierRun, run_id)
        if record is None or record.parameters_json.get('protocol') != PROTOCOL:
            raise LookupError('Эксперимент устойчивости не найден.')
        return {'run_id': record.run_id, 'batch_id': record.batch_id, **record.parameters_json}
