"""Read-only demonstration of already fitted supervised classifiers.

Inference only. Never learns from or writes labels to the employer record.
"""
from __future__ import annotations
from io import BytesIO
import re
import hashlib
import json
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

import joblib
import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from database import engine
from models import Employer, EmployerObservation, ImportBatch
from services.headcount_prediction_service import ClassifierRun, _features, _label, PROTOCOL, PREVIOUS_PROTOCOL, LEGACY_PROTOCOL

_ALLOWED = {PROTOCOL, PREVIOUS_PROTOCOL, LEGACY_PROTOCOL}
_BANDS = {'S1': '1–15 сотрудников', 'S2': '16–50 сотрудников', 'S3': '51 сотрудник и более'}


def _valid_run(row, batch_id):
    return (row.batch_id == batch_id and
            row.parameters_json.get('protocol') in _ALLOWED and
            bool(row.model_data))


def _models(session, batch_id):
    # Limit scan to one batch. Archived stability runs are excluded by protocol.
    stmt = select(ClassifierRun).where(ClassifierRun.batch_id == batch_id).order_by(ClassifierRun.run_id.desc())
    return [r for r in session.scalars(stmt) if _valid_run(r, batch_id)]


def comparison_key(params):
    """Only compare metrics from the same observation split and protocol."""
    split=params.get('split') or {}
    train=split.get('train_observation_ids'); test=split.get('test_observation_ids')
    if not train or not test:
        return None
    signature=[params.get('protocol'),params.get('features'),sorted(train),sorted(test)]
    return hashlib.sha256(json.dumps(signature,ensure_ascii=False,sort_keys=True).encode()).hexdigest()


def list_models(batch_id):
    with Session(engine) as session:
        if session.get(ImportBatch, batch_id) is None:
            raise LookupError('Загрузка не найдена.')
        return [
            {'run_id': r.run_id, 'model': r.parameters_json.get('best_model'),
             'created_at': r.created_at.isoformat() if r.created_at else None,
             'comparison_key': comparison_key(r.parameters_json),
             'macro_f1': (r.parameters_json.get('test_metrics') or {}).get('macro_f1'),
             'recall_s2': ((r.parameters_json.get('test_metrics') or {}).get('recall_by_class') or {}).get('S2'),
             'recall_s3': ((r.parameters_json.get('test_metrics') or {}).get('recall_by_class') or {}).get('S3')}
            for r in _models(session, batch_id)
        ]


def list_missing_employers(batch_id, limit=20):
    if not 1 <= limit <= 50:
        raise ValueError('Допустимо от 1 до 50 организаций.')
    with Session(engine) as session:
        if session.get(ImportBatch, batch_id) is None:
            raise LookupError('Загрузка не найдена.')
        rows = session.execute(select(Employer.inn, Employer.name, EmployerObservation.region_code,
                                      EmployerObservation.okved_code).join(
                EmployerObservation, EmployerObservation.employer_id == Employer.employer_id).where(
                EmployerObservation.batch_id == batch_id,
                EmployerObservation.employee_count.is_(None)).order_by(Employer.inn).limit(limit)).all()
        return [{'inn': inn, 'name': name, 'region_code': region, 'okved_code': okved}
                for inn, name, region, okved in rows]




def _explain_pipeline(model, row):
    """Local additive contributions for sklearn multinomial/binary logistic regression.

    Contributions refer to the predicted class linear score, not causal effects.
    Other estimators receive a truthful unavailable reason.
    """
    try:
        pre = model.named_steps['preprocess']
        clf = model.named_steps['classifier']
    except (AttributeError, KeyError, TypeError):
        return {'method': 'unavailable', 'message': 'Для этого конвейера локальное линейное объяснение недоступно.'}
    if not hasattr(clf, 'coef_') or not hasattr(pre, 'get_feature_names_out'):
        return {'method': 'unavailable', 'message': 'Этот алгоритм не поддерживает объяснение через коэффициенты линейной модели.'}
    try:
        fitted = pre.transform(row)
        vals = fitted.toarray()[0] if hasattr(fitted, 'toarray') else np.asarray(fitted)[0]
        names = pre.get_feature_names_out()
        predicted = str(model.predict(row)[0])
        index = list(clf.classes_).index(predicted)
        if clf.coef_.shape[0] != len(clf.classes_):
            return {'method': 'unavailable', 'message': 'Неоднозначный формат коэффициентов классификатора.'}
        contrib = np.asarray(clf.coef_[index], dtype=float) * np.asarray(vals, dtype=float)
        intercept = float(clf.intercept_[index])
        score = float(intercept + contrib.sum())
        actual_scores = np.asarray(clf.decision_function(pre.transform(row))).reshape(-1)
        # In ordinary multinomial three-class logistic regression, decision_function has three scores.
        if len(actual_scores) != len(clf.classes_) or not np.isclose(score, actual_scores[index], atol=1e-6):
            return {'method': 'unavailable', 'message': 'Сумма вкладов не совпала с линейной оценкой модели.'}
        order = sorted((i for i in range(len(contrib)) if abs(contrib[i]) > 1e-10),
                       key=lambda i: abs(contrib[i]), reverse=True)[:8]
        return {'method': 'linear_contributions', 'predicted_class': predicted,
                'intercept': round(intercept, 6), 'linear_score': round(score, 6),
                'features': [{'feature': str(names[i]), 'contribution': round(float(contrib[i]), 6)} for i in order],
                'message': 'Вклады складываются в линейную оценку выбранного класса. Это не причинное объяснение и не вероятность правильности прогноза.'}
    except (ValueError, TypeError, AttributeError, IndexError):
        return {'method': 'unavailable', 'message': 'Для сохраненной версии модели локальное объяснение недоступно.'}


def _class_probabilities(model, row):
    if not hasattr(model, 'predict_proba'):
        return None
    try:
        p = model.predict_proba(row)[0]
        classes = list(model.classes_) if hasattr(model, 'classes_') else list(model.named_steps['classifier'].classes_)
        return {str(k): round(float(v), 6) for k, v in zip(classes, p)}
    except (ValueError, TypeError, AttributeError):
        return None


def _similar_organizations(session, batch_id, inn, region, okved, name, limit=5):
    """A transparent, label-free nearest-neighbour ranking on a capped batch subset.

    No employee_count, SME category or predicted labels enter the distance.
    """
    stmt = (select(Employer.inn, Employer.name, EmployerObservation.region_code,
                   EmployerObservation.okved_code, EmployerObservation.employee_count)
            .join(EmployerObservation, EmployerObservation.employer_id == Employer.employer_id)
            .where(EmployerObservation.batch_id == batch_id)
            .order_by(Employer.inn).limit(10001))
    rows = session.execute(stmt).all()
    truncated = len(rows) > 10000
    rows = rows[:10000]
    candidates = [r for r in rows if not inn or r.inn != inn]
    if not candidates:
        return {'neighbors': [], 'searched': len(rows), 'truncated': truncated}
    clean_target = _features(region, okved, name)
    clean_names = [_features(r.region_code, r.okved_code, r.name)[3] for r in candidates]
    try:
        tfidf = TfidfVectorizer(analyzer='char', ngram_range=(3, 5), min_df=1, max_features=5000,
                                 sublinear_tf=True)
        vectors = tfidf.fit_transform([clean_target[3]] + clean_names)
        name_scores = cosine_similarity(vectors[0:1], vectors[1:]).ravel()
    except ValueError:
        name_scores = np.zeros(len(candidates))
    result = []
    for i, candidate in enumerate(candidates):
        feat = _features(candidate.region_code, candidate.okved_code, candidate.name)
        # Total is a descriptive weighted similarity, not trained probability.
        region_match = clean_target[0] != 'НЕ_УКАЗАН' and clean_target[0] == feat[0]
        class_match = clean_target[1] != 'НЕ_УКАЗАН' and clean_target[1] == feat[1]
        detailed_match = clean_target[2] != 'НЕ_УКАЗАН' and clean_target[2] == feat[2]
        name_similarity = float(name_scores[i])
        score = .20*region_match + .30*class_match + .10*detailed_match + .40*name_similarity
        if not (name_similarity > 0 or region_match or class_match):
            continue
        result.append({'inn': candidate.inn, 'name': candidate.name,
                       'region_code': candidate.region_code, 'okved_code': candidate.okved_code,
                       'employee_count': candidate.employee_count,
                       'known_segment': None if candidate.employee_count is None else (
                           'NO_EMPLOYEES' if candidate.employee_count == 0 else _label(candidate.employee_count)),
                       'similarity': round(score, 4),
                       'reasons': {'same_region': bool(region_match), 'same_okved_class': bool(class_match),
                                   'same_detailed_okved': bool(detailed_match),
                                   'name_cosine': round(name_similarity, 4)}})
    result.sort(key=lambda r: (-r['similarity'], r['inn']))
    return {'neighbors': result[:limit], 'searched': len(rows), 'truncated': truncated,
            'method': 'TF-IDF названия + совпадение региона/ОКВЭД; веса 0.4/0.2/0.3/0.1. Это сходство, не вероятность сделки.'}


def predict(batch_id, run_ids, *, inn=None, employer=None):
    """Return inference by 1–3 stored models. Same features passed to all models."""
    if not isinstance(run_ids, list) or not 1 <= len(run_ids) <= 3 or len(set(run_ids)) != len(run_ids):
        raise ValueError('Выбери от одной до трех разных моделей.')
    if (inn is None) == (employer is None):
        raise ValueError('Укажи либо ИНН, либо характеристики организации.')
    with Session(engine) as session:
        batch = session.get(ImportBatch, batch_id)
        if batch is None:
            raise LookupError('Загрузка не найдена.')
        if inn is not None:
            if not re.fullmatch(r'[0-9]{10}', inn):
                raise ValueError('ИНН юридического лица должен содержать 10 цифр.')
            record = session.execute(select(Employer, EmployerObservation).join(
                EmployerObservation, EmployerObservation.employer_id == Employer.employer_id).where(
                Employer.inn == inn, EmployerObservation.batch_id == batch_id)).one_or_none()
            if record is None:
                raise LookupError('Работодатель с таким ИНН не найден в выбранной загрузке.')
            company, obs = record
            name, region, okved = company.name, obs.region_code, obs.okved_code
            actual = obs.employee_count
            source = 'imported_employer'
        else:
            name = str(employer.get('name') or '').strip()
            region = str(employer.get('region_code') or '').strip()
            okved = str(employer.get('okved_code') or '').strip()
            if not name or not region or not okved:
                raise ValueError('Для ручного прогноза заполни регион, ОКВЭД и название.')
            actual = None
            source = 'manual_features'
        features = np.asarray([_features(region, okved, name)], dtype=object)
        outputs = []
        seen_algorithms = set()
        reference_key = None
        for run_id in run_ids:
            row = session.get(ClassifierRun, run_id)
            if row is None or not _valid_run(row, batch_id):
                raise LookupError('Подходящая обученная модель не найдена в этой загрузке.')
            algorithm = row.parameters_json.get('best_model')
            if algorithm in seen_algorithms:
                raise ValueError('Для сравнения выберите разные алгоритмы.')
            seen_algorithms.add(algorithm)
            key = comparison_key(row.parameters_json)
            if len(run_ids)>1 and (key is None or (reference_key is not None and key != reference_key)):
                raise ValueError('Для сравнения нужны модели с одинаковыми признаками и разделением наблюдений. Выполните новое обучение.')
            reference_key = key
            # Only deserialize bytes produced by our own application and held in trusted DB.
            model = joblib.load(BytesIO(row.model_data))
            label = str(model.predict(features)[0])
            if label not in _BANDS:
                raise ValueError('Модель вернула неизвестную группу.')
            metrics = row.parameters_json.get('test_metrics') or {}
            outputs.append({'run_id': row.run_id, 'model': row.parameters_json.get('best_model'),
                            'predicted_segment': label, 'predicted_range': _BANDS[label],
                            'test_macro_f1': metrics.get('macro_f1'),
                            'test_recall_segment': (metrics.get('recall_by_class') or {}).get(label),
                            'class_probabilities': _class_probabilities(model, features),
                            'explanation': _explain_pipeline(model, features)})
        factual_segment = None if actual is None else ('NO_EMPLOYEES' if actual == 0 else _label(actual))
        similar = _similar_organizations(session, batch_id, inn, region, okved, name)
        return {
            'similar_organizations': similar,
            'batch_id': batch_id, 'snapshot_date': batch.snapshot_date.isoformat(),
            'source': source, 'inn': inn, 'name': name, 'region_code': region,
            'okved_code': okved, 'actual_employee_count': actual,
            'actual_segment': factual_segment,
            'predictions': outputs,
            'models_agree': len({r['predicted_segment'] for r in outputs}) == 1,
            'note': 'Модель оценивает диапазон по региону, ОКВЭД и названию. Численность и категория МСП не передаются модели. Это не подтвержденные данные ФНС и не прогноз сделки.'
        }
