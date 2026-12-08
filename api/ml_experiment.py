"""Independent holdout evaluation and inference for stored K-means parameters."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from services import ml_experiment_service as service

router = APIRouter()

class PredictRequest(BaseModel):
    counts: list[int] = Field(min_length=1, max_length=5000)


def _call(func, *args):
    try:
        return func(*args)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

@router.post("/api/batches/{batch_id}/ml-experiment")
def train_holdout(batch_id: int):
    return _call(service.run_experiment, batch_id)

@router.get("/api/ml-experiments/{run_id}")
def get_holdout(run_id: int):
    return _call(service.read_experiment, run_id)

@router.post("/api/ml-experiments/{run_id}/predict")
def predict(run_id: int, request: PredictRequest):
    return _call(service.predict_counts, run_id, request.counts)

@router.get("/api/ml-experiments/{run_id}/target-batches/{batch_id}")
def predict_batch(run_id: int, batch_id: int):
    return _call(service.predict_target_batch, run_id, batch_id)
