"""Read-only enrichment readiness and diagnostic paired experiment."""
from fastapi import APIRouter, HTTPException
from services import enrichment_ml_service as service

router = APIRouter(prefix='/api/enrichment-ml', tags=['enrichment-ml'])

def _call(func, batch_id):
    try:
        return func(batch_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

@router.get('/batches/{batch_id}/readiness')
def readiness(batch_id: int):
    return _call(service.readiness, batch_id)

@router.post('/batches/{batch_id}/compare')
def compare(batch_id: int):
    return _call(service.compare, batch_id)
