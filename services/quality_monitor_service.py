"""Read-only diagnostic classifier monitoring by source batch and comparison batch.

Not an external validation: observation overlap, same snapshots, provenance may
make evaluation optimistic. Never updates organization facts or model metadata.
"""
from __future__ import annotations
from collections import Counter
from io import BytesIO

import joblib
import numpy as np
from sklearn.metrics import confusion_matrix, f1_score, balanced_accuracy_score
from sqlalchemy import select
from sqlalchemy.orm import Session

from database import engine
from models import Employer, EmployerObservation, ImportBatch
from services.headcount_prediction_service import ClassifierRun, _features, _label, CLASSES
from services.ml_showcase_service import _valid_run

MAX_EVALUATE = 5000


def list_models():
    with Session(engine) as session:
        rows = session.scalars(select(ClassifierRun).order_by(ClassifierRun.run_id.desc())).all()
        return {'models': [
            {'run_id': row.run_id, 'training_batch_id': row.batch_id,
             'algorithm': (row.parameters_json or {}).get('best_model'),
             'saved_test_macro_f1': ((row.parameters_json or {}).get('test_metrics') or {}).get('macro_f1')}
            for row in rows if _valid_run(row, row.batch_id)
        ]}


def _rows(session, batch_id):
    return session.execute(select(
        Employer.inn, Employer.name, EmployerObservation.employee_count,
        EmployerObservation.employee_year, EmployerObservation.region_code,
        EmployerObservation.okved_code
    ).join(EmployerObservation, EmployerObservation.employer_id == Employer.employer_id)
     .where(EmployerObservation.batch_id == batch_id)
     .order_by(Employer.inn)).all()


def evaluate_predictions(records, model):
    """Pure diagnostic aggregate. Input list: (inn,name,count,year,region,okved)."""
    if len(records) > MAX_EVALUATE:
        raise ValueError(f'Для одной проверки допустимо не более {MAX_EVALUATE} организаций.')
    positive = [r for r in records if r[2] is not None and r[2] > 0]
    missing = sum(1 for r in records if r[2] is None)
    zeros = sum(1 for r in records if r[2] == 0)
    if not records:
        raise ValueError('Выбранная загрузка пуста.')
    features = np.asarray([_features(r[4], r[5], r[1]) for r in records], dtype=object)
    predictions = [str(x) for x in model.predict(features)]
    if len(predictions) != len(records) or any(p not in CLASSES for p in predictions):
        raise ValueError('Модель вернула неожиданные классы или число прогнозов.')
    actual = [_label(r[2]) for r in positive]
    predicted = [p for r, p in zip(records, predictions) if r[2] is not None and r[2] > 0]
    matrix = confusion_matrix(actual, predicted, labels=CLASSES).astype(int).tolist() if actual else [[0]*3 for _ in range(3)]
    recall = {label: (round(matrix[i][i]/sum(matrix[i]), 6) if sum(matrix[i]) else None) for i,label in enumerate(CLASSES)}
    result = {'total': len(records), 'positive': len(positive), 'missing': missing, 'zero': zeros,
              'evaluated': len(actual),
              'prediction_counts': {label: predicted.count(label) for label in CLASSES},
              'prediction_counts_all': {label: predictions.count(label) for label in CLASSES},
              'actual_counts': dict(Counter(actual)), 'confusion_matrix': matrix,
              'recall_by_class': recall,
              'macro_f1': round(float(f1_score(actual, predicted, labels=CLASSES, average='macro', zero_division=0)),6) if actual else None,
              'balanced_accuracy': round(float(balanced_accuracy_score(actual, predicted)),6) if len(set(actual)) == 3 else None,
              'employee_years': dict(sorted(Counter(str(r[3]) for r in positive).items()))}
    return result


def monitor(run_id: int, evaluation_batch_id: int):
    if run_id <= 0 or evaluation_batch_id <= 0:
        raise ValueError('Идентификаторы модели и загрузки должны быть положительными.')
    with Session(engine) as session:
        run = session.get(ClassifierRun, run_id)
        if run is None or not _valid_run(run, run.batch_id):
            raise LookupError('Сохраненная обученная модель не найдена.')
        training_batch = session.get(ImportBatch, run.batch_id)
        evaluation_batch = session.get(ImportBatch, evaluation_batch_id)
        if training_batch is None or evaluation_batch is None:
            raise LookupError('Одна из загрузок не найдена.')
        if training_batch.status != 'COMPLETED' or evaluation_batch.status != 'COMPLETED':
            raise ValueError('Можно проверять только завершенные загрузки.')
        if evaluation_batch_id == run.batch_id:
            # Same-batch data were used for train / CV / previous test; not a generalization estimate.
            same_batch = True
        else:
            same_batch = False
        records = _rows(session, evaluation_batch_id)
        if len(records) > MAX_EVALUATE:
            raise ValueError(f'В загрузке слишком много организаций для одной проверки (максимум {MAX_EVALUATE}).')
        training_records = _rows(session, run.batch_id)
        training_inns = {r[0] for r in training_records}
        training_years = {r[3] for r in training_records if r[2] is not None and r[2] > 0 and r[3] is not None}
        evaluation_years = {r[3] for r in records if r[2] is not None and r[2] > 0 and r[3] is not None}
        eval_inns = {r[0] for r in records}
        overlap = len(training_inns & eval_inns)
        # Only deserialize models stored by this application in the trusted DB.
        model = joblib.load(BytesIO(run.model_data))
        measures = evaluate_predictions(records, model)
        train_labels = [_label(r[2]) for r in training_records if r[2] is not None and r[2]>0]
        actual = [_label(r[2]) for r in records if r[2] is not None and r[2]>0]
        if train_labels and actual:
            majority = min(CLASSES, key=lambda x: (-train_labels.count(x),x))
            measures['baseline_class'] = majority
            measures['baseline_macro_f1'] = round(float(f1_score(actual,[majority]*len(actual),labels=CLASSES,average='macro',zero_division=0)),6)
            measures['training_class_counts'] = dict(Counter(train_labels))
        warnings = []
        if same_batch:
            warnings.append('Проверяется та же загрузка, на которой модель обучалась. Метрики содержат обучающие наблюдения и не оценивают обобщающую способность.')
        if overlap:
            warnings.append(f'{overlap} ИНН присутствуют и в обучающей загрузке. Возможна утечка через повторное присутствие организаций.')
        if training_batch.snapshot_date == evaluation_batch.snapshot_date:
            warnings.append('Даты срезов совпадают. Другая загрузка не означает новый независимый период.')
        if training_years & evaluation_years:
            warnings.append('Отчетные годы численности пересекаются между загрузками. Это не подтверждает проверку на будущем периоде.')
        if measures['positive'] == 0:
            warnings.append('В выбранной загрузке нет организаций с положительной известной численностью, поэтому вычислить качество невозможно.')
        elif min(measures['actual_counts'].values(), default=0) == 0 or len(measures['actual_counts']) < 3:
            warnings.append('Не все классы S1, S2, S3 представлены в проверяемой выборке. Balanced accuracy по трем классам не вычисляется.')
        if measures['positive'] < 30:
            warnings.append('Менее 30 записей с известной положительной численностью. Показатели качества нестабильны.')
        warnings.append('Это диагностическая проверка, не независимая оценка модели на новых данных. Повторные публикации и метод отбора выборки могут искажать результаты.')
        return {
            'run_id': run_id, 'algorithm': (run.parameters_json or {}).get('best_model'),
            'training_batch': {'batch_id': training_batch.batch_id, 'snapshot_date': training_batch.snapshot_date.isoformat()},
            'evaluation_batch': {'batch_id': evaluation_batch.batch_id, 'snapshot_date': evaluation_batch.snapshot_date.isoformat()},
            'same_batch': same_batch, 'overlap_inn': overlap,
            'overlapping_employee_years': sorted(training_years & evaluation_years),
            'evaluated_without_inn_overlap': len(eval_inns - training_inns),
            'saved_test_macro_f1': ((run.parameters_json or {}).get('test_metrics') or {}).get('macro_f1'),
            'diagnostic': measures, 'warnings': warnings,
        }
