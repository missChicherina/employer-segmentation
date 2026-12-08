"""Presentation-ready inference endpoints for previously trained classifiers."""
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, model_validator
from services import ml_showcase_service as svc

router = APIRouter()

class Features(BaseModel):
    region_code: str = Field(max_length=10)
    okved_code: str = Field(max_length=20)
    name: str = Field(max_length=500)

class ShowcaseRequest(BaseModel):
    run_ids: list[int] = Field(min_length=1, max_length=3)
    inn: str | None = None
    employer: Features | None = None

    @model_validator(mode='after')
    def check_choice(self):
        if (self.inn is None) == (self.employer is None):
            raise ValueError('Укажи ИНН либо ручные характеристики.')
        if len(set(self.run_ids)) != len(self.run_ids) or any(i <= 0 for i in self.run_ids):
            raise ValueError('Идентификаторы моделей должны быть уникальными положительными числами.')
        return self


def _call(func, *args, **kwargs):
    try:
        return func(*args, **kwargs)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

@router.get('/api/ml-showcase/batches/{batch_id}/models')
def models(batch_id: int):
    return _call(svc.list_models, batch_id)

@router.get('/api/ml-showcase/batches/{batch_id}/missing')
def missing(batch_id: int, limit: int = Query(default=20, ge=1, le=50)):
    return _call(svc.list_missing_employers, batch_id, limit)

@router.post('/api/ml-showcase/batches/{batch_id}/predict')
def predict(batch_id: int, request: ShowcaseRequest):
    return _call(svc.predict, batch_id, request.run_ids, inn=request.inn,
                 employer=request.employer.model_dump() if request.employer else None)
