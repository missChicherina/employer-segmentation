"""Read-only anomaly screening API."""
from fastapi import APIRouter, HTTPException
from services import anomaly_service

router = APIRouter()

@router.get('/api/anomalies/batches/{batch_id}')
def anomalies(batch_id: int):
    try:
        return anomaly_service.find_anomalies(batch_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
