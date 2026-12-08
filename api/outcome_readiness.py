"""Read-only training-label readiness API."""
from fastapi import APIRouter, HTTPException
from services import outcome_readiness_service as service

router = APIRouter(prefix='/api/outcome-readiness',tags=['outcome-readiness'])

@router.get('/batches/{batch_id}')
def report(batch_id: int):
    try:
        return service.readiness(batch_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
