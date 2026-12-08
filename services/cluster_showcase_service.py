"""Read-only K-means visualization and comparison with actual RULES runs."""
from collections import Counter, defaultdict
from math import isfinite
from sqlalchemy import select
from sqlalchemy.orm import Session
from database import engine
from models import AnalysisRun, ClusterResult, SegmentResult, EmployerObservation, ImportBatch


def list_runs(batch_id: int):
    if batch_id < 1:
        raise ValueError("Некорректный номер загрузки.")
    with Session(engine) as session:
        batch = session.get(ImportBatch, batch_id)
        if batch is None:
            raise LookupError("Загрузка не найдена.")
        runs = session.scalars(select(AnalysisRun).where(
            AnalysisRun.batch_id == batch_id,
            AnalysisRun.status == "COMPLETED",
        ).order_by(AnalysisRun.run_id.desc())).all()
        return {"batch_id": batch_id, "runs": [{
            "run_id": r.run_id, "method": r.method,
            "kind": (r.parameters_json or {}).get("experiment_protocol", "full_batch"),
            "created_at": r.started_at.isoformat() if r.started_at else None,
        } for r in runs if r.method in ("KMEANS", "RULES")]}


def _rules_for_comparison(session, cluster_run, rules_id):
    if rules_id is None:
        return None, {}
    rules = session.get(AnalysisRun, rules_id)
    if rules is None or rules.method != "RULES" or rules.status != "COMPLETED" or rules.batch_id != cluster_run.batch_id:
        raise ValueError("Для сравнения нужен завершенный расчет RULES из той же загрузки.")
    rows = session.execute(select(SegmentResult.observation_id, SegmentResult.segment_code,
        SegmentResult.result_status).where(SegmentResult.run_id == rules_id)).all()
    return rules, {int(oid): (str(code) if status == "ASSIGNED" else str(status))
                   for oid, code, status in rows}


def cluster_details(run_id: int, rules_id: int | None = None):
    with Session(engine) as session:
        run = session.get(AnalysisRun, run_id)
        if run is None or run.method != "KMEANS" or run.status != "COMPLETED":
            raise LookupError("Завершенный расчет K-means не найден.")
        batch = session.get(ImportBatch, run.batch_id)
        _, rules_map = _rules_for_comparison(session, run, rules_id)
        results = session.execute(select(ClusterResult.observation_id, ClusterResult.cluster_number,
            ClusterResult.distance_to_centroid, EmployerObservation.employee_count,
            EmployerObservation.okved_code, EmployerObservation.region_code)
            .join(EmployerObservation, ClusterResult.observation_id == EmployerObservation.observation_id)
            .where(ClusterResult.run_id == run_id, EmployerObservation.batch_id == run.batch_id)
            .order_by(ClusterResult.cluster_number, EmployerObservation.employee_count,
                      ClusterResult.observation_id)).all()
        if not results:
            raise ValueError("Для выбранного расчета нет сохраненных результатов кластеризации.")
        groups = defaultdict(list)
        intersections = Counter()
        unmatched_rules = 0
        for oid, cluster, distance, count, okved, region in results:
            if count is None or count <= 0:
                raise ValueError("Обнаружена запись кластера без положительной численности.")
            cluster = int(cluster)
            if cluster < 0:
                raise ValueError("Некорректный номер кластера.")
            groups[cluster].append((int(oid), int(count), str(okved or ""), str(region or ""),
                                    float(distance) if distance is not None else None))
            if rules_id is not None:
                label = rules_map.get(int(oid))
                if label is None:
                    unmatched_rules += 1
                else:
                    intersections[(cluster, label)] += 1
        total = len(results)
        meta = run.parameters_json or {}
        centers = meta.get("centers_employee_count_approx") or []
        summary = []
        samples = []
        for cluster in sorted(groups):
            data = groups[cluster]
            counts = sorted(x[1] for x in data)
            median = counts[len(counts)//2] if len(counts)%2 else (counts[len(counts)//2-1]+counts[len(counts)//2])/2
            summary.append({
                "cluster": cluster, "count": len(data), "share": round(len(data)/total, 6),
                "min": counts[0], "median": median, "max": counts[-1],
                "mean": round(sum(counts)/len(counts), 3),
                "center": centers[cluster] if cluster < len(centers) else None,
                "top_okved_classes": [{"code": c, "count": n} for c,n in
                    Counter(x[2][:2] if x[2] else "нет данных" for x in data).most_common(5)],
                "top_regions": [{"code": c, "count": n} for c,n in
                    Counter(x[3] or "нет данных" for x in data).most_common(5)],
            })
            # Representative, deterministic sample evenly spaced across sorted headcount values.
            step = max(1, len(data)//25)
            samples.extend({"observation_id": d[0], "employee_count": d[1], "cluster": cluster}
                           for d in data[::step][:25])
        labels = sorted({label for _,label in intersections})
        comparison = None
        if rules_id is not None:
            matching = sum(intersections.values())
            comparison = {"rules_run_id": rules_id, "matched": matching,
                "without_rules_match": unmatched_rules,
                "labels": labels,
                "matrix": [{"cluster": c, "counts": {label: intersections.get((c,label),0) for label in labels}}
                           for c in sorted(groups)],
                "note": "Строки K-means и столбцы RULES отражают одни и те же наблюдения. Номера кластеров не равны кодам сегментов."}
        return {"run_id": run_id, "batch_id": run.batch_id,
            "snapshot_date": batch.snapshot_date.isoformat() if batch else None,
            "total_clustered": total, "clusters": summary, "samples": samples,
            "comparison": comparison,
            "excluded": meta.get("excluded"),
            "feature_description": "Только положительная численность работников, log1p и StandardScaler. Регион и ОКВЭД приведены для описания, но не обучают K-means.",
            "note": "Это кластеризация по известной численности, не прогноз для организаций с отсутствующими данными."}
