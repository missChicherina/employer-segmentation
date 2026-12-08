"""Read-only dataset readiness diagnostics."""
from fastapi import APIRouter, HTTPException
from services import data_quality_service as service

router = APIRouter(prefix="/api/data-quality", tags=["data-quality"])

@router.get("/batches/{batch_id}")
def audit(batch_id: int):
    try:
        return service.audit_batch(batch_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
