"""Supervised research experiment: predict employee-count RULES bands from region/OKVED.

No payroll/sales claim is inferred. Test partition is never used for model selection.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from io import BytesIO
import re

import joblib
import numpy as np
from sklearn.base import BaseEstimator, ClassifierMixin, clone
from sklearn.compose import ColumnTransformer
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import RandomForestClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, balanced_accuracy_score, confusion_matrix, f1_score, recall_score, make_scorer
from sklearn.model_selection import StratifiedKFold, RepeatedStratifiedKFold, cross_validate, train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder
from sqlalchemy import BigInteger, DateTime, Integer, LargeBinary, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy import JSON
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from database import engine
from models import Employer, EmployerObservation, ImportBatch

SEED = 42
CLASSES = ['S1', 'S2', 'S3']
PROTOCOL = 'headcount_band_supervised_v3'
PREVIOUS_PROTOCOL = 'headcount_band_supervised_v2'
LEGACY_PROTOCOL = 'headcount_band_supervised_v1'

class _Base(DeclarativeBase):
    pass

class ClassifierRun(_Base):
    __tablename__ = 'ml_classifier_run'
    run_id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, 'sqlite'), primary_key=True, autoincrement=True)
    batch_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    parameters_json: Mapped[dict] = mapped_column(JSON().with_variant(JSONB, 'postgresql'), nullable=False)
    model_data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)


class MajorityUnderSampler(ClassifierMixin, BaseEstimator):
    """Undersample only fit() observations; safe inside sklearn CV pipelines.

    Majority cap is ratio * total minority observations. Minority cases are untouched.
    No synthetic organizations and no resampling of validation/test data.
    """
    def __init__(self, estimator=None, ratio=2.0, random_state=SEED):
        self.estimator = estimator
        self.ratio = ratio
        self.random_state = random_state

    def fit(self, X, y):
        labels, counts = np.unique(y, return_counts=True)
        if len(labels) < 2:
            raise ValueError('Для балансировки нужны минимум два класса.')
        majority = labels[np.argmax(counts)]
        major_ix = np.flatnonzero(np.asarray(y) == majority)
        minor_ix = np.flatnonzero(np.asarray(y) != majority)
        if self.ratio <= 0:
            raise ValueError('Коэффициент балансировки должен быть положительным.')
        limit = max(1, int(self.ratio * len(minor_ix)))
        if len(major_ix) > limit:
            sampled_major = np.random.default_rng(self.random_state).choice(major_ix, size=limit, replace=False)
            indices = np.sort(np.r_[sampled_major, minor_ix])
        else:
            indices = np.arange(len(y))
        base = self.estimator if self.estimator is not None else LogisticRegression(max_iter=1000)
        self.estimator_ = clone(base).fit(X[indices], np.asarray(y)[indices])
        self.classes_ = self.estimator_.classes_
        self.fit_class_counts_ = dict(Counter(np.asarray(y)[indices]))
        return self

    def predict(self, X):
        return self.estimator_.predict(X)

    def predict_proba(self, X):
        return self.estimator_.predict_proba(X)


def _label(count):
    if count <= 0:
        raise ValueError('Для обучения требуется положительная численность.')
    return 'S1' if count <= 15 else ('S2' if count <= 50 else 'S3')


def _features(region, okved, name=None):
    r = str(region).strip() if region is not None else ''
    o = str(okved).strip() if okved is not None else ''
    match = re.match(r'^\d{2}', o)
    detailed = re.match(r'^\d{2}(?:\.\d{1,2})?', o)
    legal_name = str(name or '').upper()
    legal_name = re.sub(r'ОБЩЕСТВО С ОГРАНИЧЕННОЙ ОТВЕТСТВЕННОСТЬЮ|ЗАКРЫТОЕ АКЦИОНЕРНОЕ ОБЩЕСТВО|АКЦИОНЕРНОЕ ОБЩЕСТВО', ' ', legal_name)
    legal_name = re.sub(r'\s+', ' ', legal_name).strip()
    return [r if r else 'НЕ_УКАЗАН', match.group(0) if match else 'НЕ_УКАЗАН',
            detailed.group(0) if detailed else 'НЕ_УКАЗАН', legal_name or 'НЕ_УКАЗАН']


def _pipeline(estimator, *, detailed=False, name_text=False):
    transformations = [
        ('category', OneHotEncoder(handle_unknown='ignore'), [0, 1, 2] if detailed else [0, 1]),
    ]
    if name_text:
        # Fitted separately in every CV training fold, prevents text-vocabulary leakage.
        transformations.append(('name_text', TfidfVectorizer(
            analyzer='char', ngram_range=(3, 5), min_df=2,
            max_features=4000, sublinear_tf=True), 3))
    return Pipeline([
        ('preprocess', ColumnTransformer(transformations)),
        ('classifier', estimator),
    ])


def _candidates(*, has_names=True):
    models = {
        'dummy': _pipeline(DummyClassifier(strategy='most_frequent')),
        'logreg': _pipeline(LogisticRegression(max_iter=1000, class_weight='balanced', random_state=SEED)),
        'random_forest': _pipeline(RandomForestClassifier(n_estimators=160, min_samples_leaf=2,
                                                         class_weight='balanced_subsample', random_state=SEED,
                                                         n_jobs=1)),
    }
    if has_names:
        models.update({
            'logreg_okved_detailed': _pipeline(LogisticRegression(
                max_iter=1000, class_weight='balanced', random_state=SEED), detailed=True),
            'logreg_name_text': _pipeline(LogisticRegression(
                max_iter=1000, class_weight='balanced', random_state=SEED),
                detailed=True, name_text=True),
            'logreg_name_text_c03': _pipeline(LogisticRegression(
                C=0.3, max_iter=1000, class_weight='balanced', random_state=SEED),
                detailed=True, name_text=True),
            'logreg_name_text_undersample': _pipeline(MajorityUnderSampler(
                estimator=LogisticRegression(C=0.5, max_iter=1000, random_state=SEED),
                ratio=2.0, random_state=SEED),
                detailed=True, name_text=True),
        })
    return models


def _metrics(y_true, y_pred):
    return {
        'n': int(len(y_true)),
        'accuracy': round(float(accuracy_score(y_true, y_pred)), 6),
        'balanced_accuracy': round(float(balanced_accuracy_score(y_true, y_pred)), 6),
        'macro_f1': round(float(f1_score(y_true, y_pred, labels=CLASSES, average='macro', zero_division=0)), 6),
        'confusion_matrix': confusion_matrix(y_true, y_pred, labels=CLASSES).astype(int).tolist(),
        'recall_by_class': {label: round(float(sum((np.asarray(y_true) == label) & (np.asarray(y_pred) == label))) / float(sum(np.asarray(y_true) == label)), 6) if sum(np.asarray(y_true) == label) else None for label in CLASSES},
        'actual_counts': {str(k): int(v) for k, v in sorted(Counter(y_true).items())},
        'predicted_counts': {str(k): int(v) for k, v in sorted(Counter(y_pred).items())},
    }


def evaluate_records(records, *, alternatives=None):
    """Record is (observation_id, employee_count, region_code, okved_code[, name])."""
    positive = [r for r in records if r[1] is not None and r[1] > 0]
    if len(positive) < 30:
        raise ValueError('Для эксперимента нужно не менее 30 работодателей с положительной численностью.')
    ids = [int(r[0]) for r in positive]
    if len(set(ids)) != len(ids):
        raise ValueError('Повторяющиеся идентификаторы наблюдений.')
    has_names = all(len(r) >= 5 and bool(str(r[4] or '').strip()) for r in positive)
    X = np.asarray([_features(r[2], r[3], r[4] if len(r) >= 5 else '') for r in positive], dtype=object)
    y = np.asarray([_label(r[1]) for r in positive])
    sizes = Counter(y)
    if any(sizes.get(label, 0) < 8 for label in CLASSES):
        raise ValueError('Для оценки S1, S2, S3 нужно не менее восьми организаций каждого класса.')
    x_train, x_test, y_train, y_test, id_train, id_test = train_test_split(
        X, y, np.asarray(ids), test_size=0.2, random_state=SEED, stratify=y)
    folds = (RepeatedStratifiedKFold(n_splits=3, n_repeats=3, random_state=SEED)
             if has_names else StratifiedKFold(n_splits=3, shuffle=True, random_state=SEED))
    candidates = _candidates(has_names=has_names)
    cv = []
    for name, pipe in candidates.items():
        scoring = {'macro_f1': 'f1_macro',
                   'recall_s2': make_scorer(recall_score, labels=['S2'], average='macro', zero_division=0),
                   'recall_s3': make_scorer(recall_score, labels=['S3'], average='macro', zero_division=0)}
        scores = cross_validate(pipe, x_train, y_train, scoring=scoring, cv=folds, n_jobs=1,
                                error_score='raise')
        cv.append({'model': name,
                   'cv_macro_f1_mean': round(float(np.mean(scores['test_macro_f1'])), 6),
                   'cv_macro_f1_std': round(float(np.std(scores['test_macro_f1'])), 6),
                   'cv_recall_s2_mean': round(float(np.mean(scores['test_recall_s2'])), 6),
                   'cv_recall_s3_mean': round(float(np.mean(scores['test_recall_s3'])), 6)})
    # Fixed tie-breaking for reproducibility. TEST observations are not involved in selection.
    best = sorted(cv, key=lambda row: (-row['cv_macro_f1_mean'], row['model']))[0]['model']
    model = candidates[best].fit(x_train, y_train)
    baseline = candidates['dummy'].fit(x_train, y_train)
    reference = candidates['random_forest'].fit(x_train, y_train)
    result = {
        'protocol': PROTOCOL, 'random_state': SEED,
        'features': ['region_code', 'okved_class'] + (['okved_detailed', 'organization_name_text'] if has_names else []), 'target': 'RULES_band_from_employee_count',
        'labels': CLASSES, 'excluded_features': ['employee_count', 'sme_category'],
        'split': {'train': len(x_train), 'test': len(x_test),
                  'train_observation_ids': id_train.astype(int).tolist(),
                  'test_observation_ids': id_test.astype(int).tolist()},
        'class_counts': dict(sorted(sizes.items())), 'cv_candidates': cv,
        'best_model': best, 'cv_folds': 9 if has_names else 3,
        'test_metrics': _metrics(y_test, model.predict(x_test)),
        'training_imbalance_strategy': 'weighted_models_and_fold_local_majority_undersampling',
        'reference_rf_test_metrics': _metrics(y_test, reference.predict(x_test)),
        'dummy_test_metrics': _metrics(y_test, baseline.predict(x_test)),
        'train_metrics': _metrics(y_train, model.predict(x_train)),
        'limitations': 'Разведочный прогноз диапазона по региону, ОКВЭД и при наличии названию. Не прогноз продаж и не оценка фактической численности.',
        'evaluation_note': 'Это повторное исследование на уже просмотренном тестовом наборе. Проверка новых методов носит диагностический характер. Независимое подтверждение качества требует нового среза.',
    }
    payload = BytesIO()
    joblib.dump(model, payload)
    if alternatives is not None:
        alternative_name = next(name for name in sorted(cv, key=lambda row: (-row['cv_macro_f1_mean'], row['model']))
                                if name['model'] != best and name['model'] != 'dummy')['model']
        alternative = candidates[alternative_name].fit(x_train, y_train)
        other = dict(result, best_model=alternative_name,
                     test_metrics=_metrics(y_test, alternative.predict(x_test)),
                     train_metrics=_metrics(y_train, alternative.predict(x_train)),
                     selection_note='Дополнительная модель выбрана по CV обучения, не по тестовой части.')
        blob = BytesIO(); joblib.dump(alternative, blob)
        alternatives.append((other, blob.getvalue()))
    return result, payload.getvalue()


def run_experiment(batch_id: int):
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
        alternatives = []
        metadata, model_bytes = evaluate_records(records, alternatives=alternatives)
        metadata['source_batch_id'] = batch_id
        metadata['source_count'] = len(rows)
        run = ClassifierRun(batch_id=batch_id, parameters_json=metadata, model_data=model_bytes)
        session.add(run)
        session.flush()
        extra_ids = []
        for other, blob in alternatives:
            other.update(source_batch_id=batch_id, source_count=len(rows), comparison_parent_run_id=run.run_id)
            item = ClassifierRun(batch_id=batch_id, parameters_json=other, model_data=blob)
            session.add(item); session.flush(); extra_ids.append(item.run_id)
        return {'run_id': run.run_id, 'batch_id': batch_id, 'comparison_run_ids': extra_ids, **_public(metadata)}


def _public(params):
    return {k: v for k, v in params.items() if k != 'split'} | {'split': {'train': params['split']['train'], 'test': params['split']['test']}}


def read_experiment(run_id: int):
    with Session(engine) as session:
        row = session.get(ClassifierRun, run_id)
        if row is None:
            raise LookupError('Эксперимент классификации не найден.')
        return {'run_id': row.run_id, 'batch_id': row.batch_id, **_public(row.parameters_json)}


def predict_employers(run_id: int, employers: list[dict]):
    if not employers or len(employers) > 100:
        raise ValueError('Укажи от 1 до 100 организаций.')
    with Session(engine) as session:
        row = session.get(ClassifierRun, run_id)
        if row is None or row.parameters_json.get('protocol') not in (PROTOCOL, PREVIOUS_PROTOCOL, LEGACY_PROTOCOL):
            raise LookupError('Обученная модель не найдена.')
        # Security boundary: deserialize only model bytes created by this application in trusted PostgreSQL.
        model = joblib.load(BytesIO(row.model_data))
        X = np.asarray([_features(r.get('region_code'), r.get('okved_code'), r.get('name')) for r in employers], dtype=object)
        prediction = model.predict(X)
        result = []
        for item, label in zip(employers, prediction):
            result.append({'region_code': item.get('region_code'), 'okved_code': item.get('okved_code'),
                           'name': item.get('name'), 'predicted_segment': str(label)})
        return {'run_id': run_id, 'results': result,
                'warning': 'Исследовательская оценка диапазона численности, не подтвержденный показатель ФНС.'}
