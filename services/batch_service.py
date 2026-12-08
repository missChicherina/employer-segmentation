"""Read-only batch history queries. No HTTP routing here."""
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from database import engine
from models import ImportBatch, EmployerObservation

def list_import_batches():
    """Показывает список загрузок работодателей."""

    with Session(engine) as session:
        batches = session.scalars(
            select(ImportBatch)
            .order_by(ImportBatch.batch_id.desc())
        ).all()

        result = []

        for batch in batches:
            count = session.scalar(
                select(func.count())
                .select_from(EmployerObservation)
                .where(
                    EmployerObservation.batch_id == batch.batch_id
                )
            )

            result.append({
                "batch_id": batch.batch_id,
                "source_name": batch.source_name,
                "snapshot_date": batch.snapshot_date.isoformat(),
                "status": batch.status,
                "observations_count": count,
            })

        return result
