"""Diagnostic monitoring endpoints, no writes."""
from fastapi import APIRouter, HTTPException
from services import quality_monitor_service as service

router = APIRouter()

def call(fn, *args):
    try:
        return fn(*args)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

@router.get('/api/quality-monitor/models')
def models():
    return call(service.list_models)

@router.get('/api/quality-monitor/models/{run_id}/batches/{batch_id}')
def report(run_id: int, batch_id: int):
    return call(service.monitor, run_id, batch_id)
