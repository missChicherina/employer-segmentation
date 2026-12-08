"""Read-only employer card scoped to an imported data snapshot."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from database import engine
from models import (
    AnalysisRun, Employer, EmployerObservation, ImportBatch, SegmentResult,
)


def get_employer_card(batch_id: int, inn: str, run_id: int | None = None):
    """Return a snapshot-specific employer profile, optionally with a RULES result."""
    with Session(engine) as session:
        batch = session.get(ImportBatch, batch_id)
        if batch is None:
            raise LookupError("Загрузка не найдена.")

        statement = (
            select(Employer, EmployerObservation)
            .join(
                EmployerObservation,
                EmployerObservation.employer_id == Employer.employer_id,
            )
            .where(
                Employer.inn == inn,
                EmployerObservation.batch_id == batch_id,
            )
        )
        item = session.execute(statement).one_or_none()
        if item is None:
            raise LookupError("Работодатель не найден в выбранной загрузке.")

        employer, observation = item
        result = None
        if run_id is not None:
            run = session.get(AnalysisRun, run_id)
            if run is None or run.batch_id != batch_id or run.method != "RULES":
                raise LookupError("Расчет RULES не найден для выбранной загрузки.")
            if run.status != "COMPLETED":
                raise ValueError("Расчет еще не завершен.")
            saved = session.scalar(
                select(SegmentResult).where(
                    SegmentResult.run_id == run_id,
                    SegmentResult.observation_id == observation.observation_id,
                )
            )
            if saved is not None:
                result = {
                    "run_id": run_id,
                    "segment": saved.segment_code if saved.result_status == "ASSIGNED" else saved.result_status,
                    "result_status": saved.result_status,
                    "explanation": saved.explanation,
                }

        return {
            "batch_id": batch_id,
            "snapshot_date": batch.snapshot_date.isoformat(),
            "inn": employer.inn,
            "name": employer.name,
            "ogrn": employer.ogrn,
            "sme_category": observation.sme_category,
            "employee_count": observation.employee_count,
            "employee_year": observation.employee_year,
            "okved_code": observation.okved_code,
            "region_code": observation.region_code,
            "registration_date": (
                observation.registration_date.isoformat()
                if observation.registration_date is not None else None
            ),
            "annual_income": (
                str(observation.annual_income)
                if observation.annual_income is not None else None
            ),
            "income_year": observation.income_year,
            "segment_result": result,
        }
