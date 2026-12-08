"""Read-only employer queries for a selected imported snapshot."""
from sqlalchemy import select
from sqlalchemy.orm import Session
from database import engine
from models import ImportBatch, Employer, EmployerObservation

def list_employers(batch_id: int):
    """Возвращает работодателей выбранной загрузки."""

    with Session(engine) as session:
        batch = session.get(ImportBatch, batch_id)

        if batch is None:
            raise LookupError("Загрузка не найдена.")

        rows = session.execute(
            select(
                Employer.inn,
                Employer.name,
                EmployerObservation.employee_count,
                EmployerObservation.employee_year,
                EmployerObservation.sme_category,
                EmployerObservation.region_code,
                EmployerObservation.okved_code,
                EmployerObservation.registration_date,
            )
            .select_from(EmployerObservation)
            .join(
                Employer,
                Employer.employer_id
                == EmployerObservation.employer_id,
            )
            .where(EmployerObservation.batch_id == batch_id)
            .order_by(Employer.inn)
        ).all()

        return {
            "batch_id": batch_id,
            "snapshot_date": batch.snapshot_date.isoformat(),
            "total": len(rows),
            "employers": [
                {
                    "inn": row.inn,
                    "name": row.name,
                    "employee_count": row.employee_count,
                    "employee_year": row.employee_year,
                    "sme_category": row.sme_category,
                    "region_code": row.region_code,
                    "okved_code": row.okved_code,
                    "registration_date": (
                        row.registration_date.isoformat()
                        if row.registration_date else None
                    ),
                }
                for row in rows
            ],
        }
