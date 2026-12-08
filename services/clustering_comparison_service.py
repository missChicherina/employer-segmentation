"""Exploratory comparison of persisted K-means and Ward clustering on identical observations.

No database writes. A single known positive-headcount feature is used for both
algorithms. The saved K-means labels are read, never recomputed.
"""
from __future__ import annotations

from collections import Counter, defaultdict

import numpy as np
from sklearn.cluster import AgglomerativeClustering
from sklearn.metrics import adjusted_rand_score, silhouette_score
from sklearn.preprocessing import StandardScaler
from sqlalchemy import select
from sqlalchemy.orm import Session

from database import engine
from models import AnalysisRun, ClusterResult, EmployerObservation, ImportBatch

MAX_ITEMS = 2000  # Ward requires quadratic memory/time in the number of observations.


def compare_vectors(observation_ids, counts, stored_labels, k=3):
    """Pure scientific calculation; observations must correspond one-to-one."""
    if k < 2 or k > 8:
        raise ValueError("Допустимое число кластеров от 2 до 8.")
    n = len(observation_ids)
    if n < k + 1:
        raise ValueError("Для оценки силуэта требуется больше организаций, чем кластеров.")
    if n > MAX_ITEMS:
        raise ValueError(f"Для Ward допускается не более {MAX_ITEMS} организаций за один расчет.")
    if n != len(counts) or n != len(stored_labels) or len(set(observation_ids)) != n:
        raise ValueError("Сопоставление наблюдений и результатов K-means некорректно.")
    if any(v is None or int(v) <= 0 for v in counts):
        raise ValueError("Допускается только положительная известная численность.")
    if len(set(stored_labels)) != k:
        raise ValueError("В сохраненном K-means количество кластеров не совпадает с выбранным k.")
    if len(set(counts)) < k:
        raise ValueError("Для сравнения недостаточно различных значений численности.")

    values = np.asarray(counts, dtype=np.float64)
    X = StandardScaler().fit_transform(np.log1p(values).reshape(-1, 1))
    ward = AgglomerativeClustering(n_clusters=k, linkage="ward")
    ward_labels = ward.fit_predict(X)
    km_labels = np.asarray(stored_labels, dtype=int)
    if len(set(ward_labels)) != k:
        raise ValueError("Агломеративный алгоритм не сформировал требуемое число кластеров.")
    # Silhouette may be calculated for 2 <= unique_labels < n. Strict k < n above.
    km_silhouette = float(silhouette_score(X, km_labels))
    ward_silhouette = float(silhouette_score(X, ward_labels))
    ari = float(adjusted_rand_score(km_labels, ward_labels))

    def profile(labels):
        groups = defaultdict(list)
        for count, label in zip(counts, labels):
            groups[int(label)].append(int(count))
        out = []
        for label in sorted(groups):
            group = sorted(groups[label]); length = len(group)
            out.append({"cluster": label, "organizations": length,
                "share": round(length / n, 6), "min": group[0],
                "median": float(np.median(group)), "max": group[-1],
                "average": round(float(np.mean(group)), 3)})
        return out

    def cross():
        matrix = Counter((int(a), int(b)) for a, b in zip(km_labels, ward_labels))
        return [{"kmeans": int(a), "ward_counts": {
            str(b): matrix.get((a, b), 0) for b in sorted(set(ward_labels))}}
            for a in sorted(set(km_labels))]

    return {"total": n, "k": k,
        "kmeans": {"silhouette": round(km_silhouette, 6), "profiles": profile(km_labels)},
        "ward": {"silhouette": round(ward_silhouette, 6), "profiles": profile(ward_labels)},
        "adjusted_rand_index": round(ari, 6), "matrix": cross(),
        "ward_clusters": sorted(int(x) for x in set(ward_labels)),
        "notes": [
            "Для обоих алгоритмов используется одно значение: log1p(численности), затем StandardScaler.",
            "K-means взят из сохраненного расчета, Ward обучен при открытии отчета.",
            "Silhouette отражает разделимость на тех же данных, а не прогнозную точность.",
            "ARI показывает согласованность разбиений без учета номеров кластеров; ARI=1 означает полное совпадение.",
            "Сравнение выполняется на тех же организациях. Кластер не является прогнозом и не эквивалентен S1/S2/S3.",
        ]}


def compare_saved_run(run_id: int):
    with Session(engine) as session:
        run = session.get(AnalysisRun, run_id)
        if run is None or run.method != "KMEANS" or run.status != "COMPLETED":
            raise LookupError("Завершенный расчет K-means не найден.")
        batch = session.get(ImportBatch, run.batch_id)
        rows = session.execute(select(
            ClusterResult.observation_id, ClusterResult.cluster_number,
            EmployerObservation.employee_count
        ).join(EmployerObservation, ClusterResult.observation_id == EmployerObservation.observation_id)
        .where(ClusterResult.run_id == run_id, EmployerObservation.batch_id == run.batch_id)
        .order_by(ClusterResult.observation_id)).all()
        if not rows:
            raise ValueError("У расчета нет сохраненных назначений кластеров.")
        ids, labels, counts = zip(*rows)
        if any(label is None for label in labels):
            raise ValueError("Сохраненный расчет содержит пустой номер кластера.")
        k = len(set(labels))
        result = compare_vectors(ids, counts, labels, k)
        result.update({"run_id": run_id, "batch_id": run.batch_id,
            "snapshot_date": batch.snapshot_date.isoformat() if batch else None,
            "protocol": (run.parameters_json or {}).get("experiment_protocol", "full_batch")})
        if result["protocol"] != "full_batch":
            result["notes"].append("Выбран сохраненный расчет K-means с экспериментальным протоколом: сохраненные назначения могут происходить из отдельного обучающего/тестового разбиения.")
        return result
