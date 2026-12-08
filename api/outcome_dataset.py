"""V31: preliminary read-only documented outcome dataset report."""
from fastapi import APIRouter, HTTPException
from services import outcome_dataset_service

router = APIRouter(prefix='/api/outcome-dataset', tags=['outcome-dataset'])

@router.get('/batches/{batch_id}')
def report(batch_id: int):
    try:
        return outcome_dataset_service.dataset_report(batch_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
