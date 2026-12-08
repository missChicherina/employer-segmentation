"""HTTP endpoints for existing analysis results and run history."""
from fastapi import APIRouter, HTTPException
from services.results_service import (
    read_segmentation_results,
    read_clustering_results,
    list_analysis_runs,
)

router = APIRouter()

@router.get("/api/runs/{run_id}/results")
def get_segmentation_results(run_id: int):
    try:
        return read_segmentation_results(run_id)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error

@router.get("/api/runs/{run_id}/clusters")
def get_clustering_results(run_id: int):
    try:
        return read_clustering_results(run_id)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error

@router.get("/api/analysis-runs")
def get_analysis_runs(batch_id: int):
    try:
        return list_analysis_runs(batch_id)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
