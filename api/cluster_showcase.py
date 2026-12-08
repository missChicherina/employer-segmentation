"""Read-only cluster dashboard endpoints."""
from fastapi import APIRouter, HTTPException, Query
from services import cluster_showcase_service as service

router = APIRouter()

def call(fn, *args):
    try:
        return fn(*args)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

@router.get("/api/cluster-showcase/batches/{batch_id}/runs")
def runs(batch_id: int):
    return call(service.list_runs, batch_id)

@router.get("/api/cluster-showcase/runs/{run_id}")
def details(run_id: int, rules_id: int | None = Query(default=None, gt=0)):
    return call(service.cluster_details, run_id, rules_id)
