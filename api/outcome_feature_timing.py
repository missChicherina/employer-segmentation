"""V34. Read-only historical availability audit for bank outreach features."""
from fastapi import APIRouter, HTTPException
from services import outcome_feature_timing_service as service

router = APIRouter(prefix='/api/outcome-feature-timing', tags=['outcome-feature-timing'])

@router.get('/batches/{batch_id}')
def report(batch_id: int):
    try:
        return service.timing_report(batch_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
