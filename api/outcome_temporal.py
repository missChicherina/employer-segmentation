"""V30: read-only temporal holdout audit endpoint."""
from fastapi import APIRouter, HTTPException
from services import outcome_temporal_service

router = APIRouter(prefix='/api/outcome-temporal', tags=['outcome-temporal'])

@router.get('/batches/{batch_id}')
def report(batch_id: int):
    try:
        return outcome_temporal_service.temporal_report(batch_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
