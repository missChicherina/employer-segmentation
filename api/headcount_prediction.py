"""HTTP interface for supervised headcount-band research experiments."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from services import headcount_prediction_service as service

router = APIRouter()

class EmployerFeatures(BaseModel):
    region_code: str | None = Field(default=None, max_length=10)
    okved_code: str | None = Field(default=None, max_length=20)
    name: str | None = Field(default=None, max_length=500)

class PredictionRequest(BaseModel):
    employers: list[EmployerFeatures] = Field(min_length=1, max_length=100)


def _call(fn, *args):
    try:
        return fn(*args)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

@router.post('/api/batches/{batch_id}/headcount-prediction')
def train(batch_id: int):
    return _call(service.run_experiment, batch_id)

@router.get('/api/headcount-predictions/{run_id}')
def read(run_id: int):
    return _call(service.read_experiment, run_id)

@router.post('/api/headcount-predictions/{run_id}/predict')
def predict(run_id: int, request: PredictionRequest):
    return _call(service.predict_employers, run_id, [r.model_dump() for r in request.employers])
