"""Read-only research API for K-means and Ward comparison."""
from fastapi import APIRouter, HTTPException
from services import clustering_comparison_service as service

router = APIRouter()

@router.get('/api/clustering-comparison/runs/{run_id}')
def compare(run_id: int):
    try:
        return service.compare_saved_run(run_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
