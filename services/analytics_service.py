"""Aggregate saved rule-based segmentation results from PostgreSQL.

Read-only service, retains the response schema used by the frontend.
"""
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from database import engine
from models import AnalysisRun, ImportBatch, Employer, EmployerObservation, SegmentResult

def build_rules_analytics(run_id: int):
    """Аналитика одного сохраненного расчета RULES из PostgreSQL."""
    from collections import Counter
    from statistics import mean, median

    with Session(engine) as session:
        run = session.get(AnalysisRun, run_id)
        if run is None or run.method != "RULES":
            raise HTTPException(status_code=404, detail="Расчет по правилам не найден.")
        if run.status != "COMPLETED":
            raise HTTPException(status_code=409, detail="Расчет еще не завершен.")

        batch = session.get(ImportBatch, run.batch_id)
        rows = session.execute(
            select(
                Employer.inn,
                Employer.name,
                EmployerObservation.employee_count,
                EmployerObservation.employee_year,
                EmployerObservation.sme_category,
                EmployerObservation.region_code,
                EmployerObservation.okved_code,
                SegmentResult.segment_code,
                SegmentResult.result_status,
            )
            .select_from(SegmentResult)
            .join(
                EmployerObservation,
                SegmentResult.observation_id == EmployerObservation.observation_id,
            )
            .join(
                Employer,
                EmployerObservation.employer_id == Employer.employer_id,
            )
            .where(
                SegmentResult.run_id == run_id,
                EmployerObservation.batch_id == run.batch_id,
            )
            .order_by(Employer.inn)
        ).all()

        employers = []
        for row in rows:
            segment = row.segment_code if row.result_status == "ASSIGNED" else row.result_status
            okved_class = (row.okved_code or "")[:2]
            employers.append({
                "inn": row.inn,
                "name": row.name,
                "employee_count": row.employee_count,
                "employee_year": row.employee_year,
                "sme_category": row.sme_category,
                "region_code": row.region_code or "",
                "okved_code": row.okved_code or "",
                "okved_class": okved_class,
                "segment": segment,
            })

        segments = ["S1", "S2", "S3", "NO_EMPLOYEES", "MISSING_DATA"]
        segment_counts = Counter(item["segment"] for item in employers)
        regions = Counter(item["region_code"] or "Не указан" for item in employers)
        activities = Counter(item["okved_class"] or "Не указан" for item in employers)
        categories = Counter(item["sme_category"] or "Не указана" for item in employers)
        counts = [item["employee_count"] for item in employers if item["employee_count"] is not None and item["employee_count"] > 0]

        cross_tab = {}
        for category in sorted(categories):
            cross_tab[category] = {
                segment: sum(
                    1 for item in employers
                    if (item["sme_category"] or "Не указана") == category
                    and item["segment"] == segment
                )
                for segment in segments
            }

        return {
            "run_id": run_id,
            "batch_id": run.batch_id,
            "source_name": batch.source_name,
            "snapshot_date": batch.snapshot_date.isoformat(),
            "total": len(employers),
            "segment_counts": {key: segment_counts[key] for key in segments},
            "regions": dict(regions.most_common()),
            "okved_classes": dict(activities.most_common()),
            "sme_categories": dict(categories.most_common()),
            "positive_employee_count": len(counts),
            "mean_employee_count": round(mean(counts), 2) if counts else None,
            "median_employee_count": median(counts) if counts else None,
            "category_segment_matrix": cross_tab,
            "employers": employers,
        }

