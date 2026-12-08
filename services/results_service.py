"""Read-only queries for saved RULES and KMEANS analyses."""
from sqlalchemy import select
from sqlalchemy.orm import Session
from database import engine
from models import AnalysisRun, ImportBatch, Employer, EmployerObservation, SegmentResult, ClusterResult

def read_segmentation_results(run_id: int):
    """Показывает результаты выбранного расчета."""

    with Session(engine) as session:
        run = session.get(AnalysisRun, run_id)

        if run is None or run.method != "RULES":
            raise LookupError("Расчет сегментации не найден.")

        rows = session.execute(
            select(
                Employer.inn,
                Employer.name,
                EmployerObservation.employee_count,
                SegmentResult.segment_code,
                SegmentResult.result_status,
                SegmentResult.explanation,
            )
            .select_from(SegmentResult)
            .join(
                EmployerObservation,
                SegmentResult.observation_id
                == EmployerObservation.observation_id,
            )
            .join(
                Employer,
                EmployerObservation.employer_id
                == Employer.employer_id,
            )
            .where(SegmentResult.run_id == run_id)
            .order_by(Employer.inn)
        ).all()

        return {
            "run_id": run.run_id,
            "batch_id": run.batch_id,
            "status": run.status,
            "total": len(rows),
            "results": [
                {
                    "inn": row.inn,
                    "name": row.name,
                    "employee_count": row.employee_count,
                    "segment_code": row.segment_code,
                    "result_status": row.result_status,
                    "explanation": row.explanation,
                }
                for row in rows
            ],
        }


def read_clustering_results(run_id: int):
    """Возвращает результаты K-means."""

    with Session(engine) as session:
        run = session.get(AnalysisRun, run_id)

        if run is None or run.method != "KMEANS":
            raise LookupError("Расчет K-means не найден.")

        batch = session.get(ImportBatch, run.batch_id)

        rows = session.execute(
            select(
                Employer.inn,
                Employer.name,
                EmployerObservation.employee_count,
                EmployerObservation.registration_date,
                ClusterResult.cluster_number,
                ClusterResult.distance_to_centroid,
            )
            .select_from(ClusterResult)
            .join(
                EmployerObservation,
                ClusterResult.observation_id
                == EmployerObservation.observation_id,
            )
            .join(
                Employer,
                EmployerObservation.employer_id
                == Employer.employer_id,
            )
            .where(ClusterResult.run_id == run_id)
            .order_by(
                ClusterResult.cluster_number,
                Employer.inn,
            )
        ).all()

        from clustering import calculate_age

        features = (run.parameters_json or {}).get("features", [])
        uses_age = "organization_age_years" in features
        results = []

        for row in rows:
            age = (
                calculate_age(row.registration_date, batch.snapshot_date)
                if uses_age and row.registration_date is not None
                else None
            )

            results.append({
                "inn": row.inn,
                "name": row.name,
                "employee_count": row.employee_count,
                "organization_age_years": age,
                "cluster_number": row.cluster_number,
                "distance_to_centroid": round(
                    row.distance_to_centroid, 6
                ),
            })

        return {
            "run_id": run.run_id,
            "batch_id": run.batch_id,
            "snapshot_date": batch.snapshot_date.isoformat(),
            "status": run.status,
            "total_clustered": len(results),
            "excluded": (run.parameters_json or {}).get("excluded", {}),
            "features": features,
            "centers_employee_count_approx": (run.parameters_json or {}).get("centers_employee_count_approx"),
            "results": results,
        }


def list_analysis_runs(batch_id: int):
    """История расчетов выбранной загрузки."""

    with Session(engine) as session:
        batch = session.get(ImportBatch, batch_id)

        if batch is None:
            raise LookupError("Загрузка не найдена.")

        runs = session.scalars(
            select(AnalysisRun)
            .where(AnalysisRun.batch_id == batch_id)
            .order_by(AnalysisRun.run_id.desc())
        ).all()

        return [
            {
                "run_id": run.run_id,
                "method": run.method,
                "status": run.status,
                "started_at": run.started_at.isoformat(),
                "completed_at": (
                    run.completed_at.isoformat()
                    if run.completed_at else None
                ),
            }
            for run in runs
        ]


