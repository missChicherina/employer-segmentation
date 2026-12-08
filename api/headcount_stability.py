"""Routes for paired, repeated holdout diagnostics."""
from fastapi import APIRouter, HTTPException
from services import headcount_stability_service as service

router = APIRouter()


def _call(fn, *args):
    try:
        return fn(*args)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post('/api/batches/{batch_id}/headcount-stability')
def train(batch_id: int):
    return _call(service.run_stability, batch_id)


@router.get('/api/headcount-stability/{run_id}')
def read(run_id: int):
    return _call(service.read_stability, run_id)
