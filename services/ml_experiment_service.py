"""Holdout evaluation for one-feature K-means; no labels or fabricated features."""
from collections import Counter
from datetime import datetime, timezone

import numpy as np
import sklearn
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_score
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import StandardScaler
from sqlalchemy import select
from sqlalchemy.orm import Session

from database import engine
from models import AnalysisRun, ClusterResult, EmployerObservation, ImportBatch

RANDOM_STATE = 42
MAX_EXPERIMENT_K = 6


def _validated_counts(counts):
    data = np.asarray(counts, dtype=float)
    if data.ndim != 1 or not len(data) or not np.isfinite(data).all() or (data <= 0).any():
        raise ValueError("Нужна непустая последовательность конечных положительных значений численности.")
    return data


def _predict(counts, model_data):
    data = _validated_counts(counts)
    mean = float(model_data["scaler_mean"][0])
    scale = float(model_data["scaler_scale"][0])
    centers = np.asarray(model_data["centers_scaled"], dtype=float).reshape(-1)
    if scale <= 0 or not np.isfinite(centers).all():
        raise ValueError("Сохраненные параметры модели некорректны.")
    scaled = (np.log1p(data) - mean) / scale
    distances = np.abs(scaled[:, None] - centers[None, :])
    labels = np.argmin(distances, axis=1)
    return labels.tolist(), distances[np.arange(len(data)), labels].tolist()


def _score(model, features):
    labels = model.predict(features)
    distances = model.transform(features)
    sq = distances[np.arange(len(labels)), labels] ** 2
    result = {"n": len(labels), "inertia_per_observation": round(float(np.mean(sq)), 6),
              "cluster_counts": dict(sorted(Counter(str(int(x)) for x in labels).items()))}
    if 1 < len(set(labels)) < len(labels):
        result["silhouette"] = round(float(silhouette_score(features, labels)), 6)
    else:
        result["silhouette"] = None
    return result


def evaluate_counts(counts, observation_ids=None, max_k=MAX_EXPERIMENT_K):
    """Split before fit; all transformations trained on training partition only."""
    values = _validated_counts(counts)
    if len(values) < 20 or len(np.unique(values)) < 3:
        raise ValueError("Для проверки нужны не менее 20 наблюдений и три различных значения численности.")
    if observation_ids is None:
        observation_ids = list(range(len(values)))
    if len(observation_ids) != len(values) or len(set(observation_ids)) != len(values):
        raise ValueError("Идентификаторы наблюдений должны быть уникальными.")
    if not 2 <= max_k <= MAX_EXPERIMENT_K:
        raise ValueError("Допустимое максимальное число кластеров от 2 до 6.")

    # Stratification is only for representative holdout sampling; RULES labels never train K-means.
    bins = np.where(values <= 15, 0, np.where(values <= 50, 1, 2))
    bin_sizes = Counter(bins.tolist())
    stratify = bins if len(bin_sizes) > 1 and min(bin_sizes.values()) >= 2 else None
    indices = np.arange(len(values))
    train_idx, test_idx = train_test_split(indices, test_size=0.2,
                                          random_state=RANDOM_STATE, stratify=stratify)
    train, test = values[train_idx], values[test_idx]
    scaler = StandardScaler()
    train_x = scaler.fit_transform(np.log1p(train).reshape(-1, 1))
    test_x = scaler.transform(np.log1p(test).reshape(-1, 1))
    unique_train = len(np.unique(train))
    if unique_train < 3:
        raise ValueError("После разделения в обучающей части недостаточно различных значений.")

    candidates = []
    for k in range(2, min(max_k, unique_train, len(train) - 1) + 1):
        trial = KMeans(n_clusters=k, init="k-means++", n_init=10, max_iter=300,
                       random_state=RANDOM_STATE).fit(train_x)
        train_metrics = _score(trial, train_x)
        test_metrics = _score(trial, test_x)
        candidates.append({"k": k, "train_silhouette": train_metrics["silhouette"],
                           "test_silhouette": test_metrics["silhouette"],
                           "train_inertia_per_observation": train_metrics["inertia_per_observation"],
                           "test_inertia_per_observation": test_metrics["inertia_per_observation"]})

    if unique_train < 3:
        raise ValueError("Для трех кластеров недостаточно разных значений численности.")
    model = KMeans(n_clusters=3, init="k-means++", n_init=10, max_iter=300,
                   random_state=RANDOM_STATE).fit(train_x)
    order = np.argsort(model.cluster_centers_.reshape(-1))
    centers_sorted = model.cluster_centers_[order].reshape(-1)
    metadata = {
        "experiment_protocol": "holdout_80_20_v1", "features": ["employee_count"],
        "headcount_transform": "log1p", "scaler": "StandardScaler",
        "scaler_mean": scaler.mean_.tolist(), "scaler_scale": scaler.scale_.tolist(),
        "centers_scaled": centers_sorted.reshape(-1, 1).tolist(),
        "centers_employee_count_approx": [round(float(x), 3) for x in
            np.expm1(scaler.inverse_transform(centers_sorted.reshape(-1, 1)).reshape(-1))],
        "n_clusters": 3, "random_state": RANDOM_STATE, "n_init": 10,
        "init": "k-means++", "max_iter": 300, "sklearn_version": sklearn.__version__,
        "feature_period": "employee_year for each observation",
        "cluster_labels_order": "ascending_headcount_centers",
        "train_observation_ids": [int(observation_ids[i]) for i in train_idx],
        "test_observation_ids": [int(observation_ids[i]) for i in test_idx],
        "train_metrics": _score(model, train_x), "test_metrics": _score(model, test_x),
        "k_comparison": candidates, "inertia": float(model.inertia_),
        "iterations": int(model.n_iter_),
    }
    labels, distances = _predict(values, metadata)
    return labels, distances, metadata


def run_experiment(batch_id):
    if batch_id < 1:
        raise ValueError("Некорректный номер загрузки.")
    with Session(engine) as session, session.begin():
        batch = session.get(ImportBatch, batch_id)
        if batch is None:
            raise LookupError("Загрузка не найдена.")
        if batch.status != "COMPLETED":
            raise ValueError("Загрузка должна быть завершена.")
        all_rows = session.scalars(select(EmployerObservation).where(
            EmployerObservation.batch_id == batch_id).order_by(EmployerObservation.observation_id)).all()
        positive = [row for row in all_rows if row.employee_count is not None and row.employee_count > 0]
        if any(row.employee_count is not None and row.employee_count < 0 for row in all_rows):
            raise ValueError("Обнаружена отрицательная численность.")
        labels, distances, params = evaluate_counts([r.employee_count for r in positive],
                                                    [r.observation_id for r in positive])
        params["included_count"] = len(positive)
        params["excluded"] = {"zero_headcount": sum(r.employee_count == 0 for r in all_rows),
                              "missing_headcount": sum(r.employee_count is None for r in all_rows)}
        run = AnalysisRun(batch_id=batch_id, method="KMEANS", rule_set_id=None,
                          parameters_json=params, status="RUNNING")
        session.add(run)
        session.flush()
        for row, label, distance in zip(positive, labels, distances):
            session.add(ClusterResult(run_id=run.run_id, observation_id=row.observation_id,
                                      cluster_number=int(label), distance_to_centroid=float(distance)))
        run.status = "COMPLETED"
        run.completed_at = datetime.now(timezone.utc)
        return {"run_id": run.run_id, "batch_id": batch_id, "status": "COMPLETED",
                "included": len(positive), "excluded": params["excluded"],
                "centers_employee_count_approx": params["centers_employee_count_approx"],
                "train": params["train_metrics"], "test": params["test_metrics"],
                "k_comparison": params["k_comparison"]}


def read_experiment(run_id):
    with Session(engine) as session:
        run = session.get(AnalysisRun, run_id)
        if run is None or run.method != "KMEANS" or run.parameters_json.get("experiment_protocol") != "holdout_80_20_v1":
            raise LookupError("Экспериментальный расчет K-means не найден.")
        return {"run_id": run.run_id, "batch_id": run.batch_id,
                "status": run.status, "included": run.parameters_json["included_count"],
                "excluded": run.parameters_json["excluded"],
                "train": run.parameters_json["train_metrics"],
                "test": run.parameters_json["test_metrics"],
                "k_comparison": run.parameters_json["k_comparison"],
                "centers_employee_count_approx": run.parameters_json["centers_employee_count_approx"]}


def predict_counts(run_id, counts):
    if len(counts) > 5000:
        raise ValueError("За один запрос допускается не более 5000 организаций.")
    with Session(engine) as session:
        run = session.get(AnalysisRun, run_id)
        if run is None or run.method != "KMEANS" or run.status != "COMPLETED" or run.parameters_json.get("experiment_protocol") != "holdout_80_20_v1":
            raise LookupError("Обученная экспериментальная модель не найдена.")
        labels, distances = _predict(counts, run.parameters_json)
        return {"run_id": run_id, "count": len(labels), "results": [
            {"employee_count": count, "cluster": label, "distance_to_centroid": round(float(distance), 6)}
            for count, label, distance in zip(counts, labels, distances)]}


def predict_target_batch(run_id, target_batch_id):
    with Session(engine) as session:
        run = session.get(AnalysisRun, run_id)
        if run is None or run.method != "KMEANS" or run.status != "COMPLETED" or run.parameters_json.get("experiment_protocol") != "holdout_80_20_v1":
            raise LookupError("Обученная экспериментальная модель не найдена.")
        if run.batch_id == target_batch_id:
            raise ValueError("Целевая загрузка должна отличаться от обучающей.")
        batch = session.get(ImportBatch, target_batch_id)
        if batch is None:
            raise LookupError("Целевая загрузка не найдена.")
        if batch.status != "COMPLETED":
            raise ValueError("Целевая загрузка должна быть завершена.")
        rows = session.scalars(select(EmployerObservation).where(
            EmployerObservation.batch_id == target_batch_id).order_by(EmployerObservation.observation_id)).all()
        positive = [row for row in rows if row.employee_count is not None and row.employee_count > 0]
        labels, distances = _predict([r.employee_count for r in positive], run.parameters_json) if positive else ([], [])
        return {"run_id": run_id, "target_batch_id": target_batch_id, "total": len(rows),
                "included": len(positive), "excluded": len(rows) - len(positive),
                "excluded_zero": sum(r.employee_count==0 for r in rows), "excluded_missing": sum(r.employee_count is None for r in rows),
                "cluster_counts": dict(sorted(Counter(str(x) for x in labels).items())),
                "first_20": [{"observation_id": r.observation_id, "employee_count": r.employee_count,
                              "cluster": label, "distance_to_centroid": round(float(distance), 6)}
                             for r, label, distance in list(zip(positive, labels, distances))[:20]],
                "note": "Применение без повторного обучения; результат не сохраняется в БД."}
