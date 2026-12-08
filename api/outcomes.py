"""Register actual B2B/payroll interactions and inspect label readiness."""
from datetime import date
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from services import outcome_service as service

router = APIRouter(prefix='/api/business-outcomes', tags=['business-outcomes'])

class OutcomeCreate(BaseModel):
    batch_id: int = Field(ge=1)
    inn: str
    scenario: str
    contact_date: date
    status: str
    result_date: date | None = None
    document_ref: str

@router.post('')
def create(payload: OutcomeCreate):
    try:
        return service.save(**payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

@router.get('/batches/{batch_id}')
def by_batch(batch_id: int):
    try:
        return service.report(batch_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


class OutcomeComplete(BaseModel):
    status: str
    result_date: date
    document_ref: str

@router.post('/{outcome_id}/complete')
def complete(outcome_id: int, payload: OutcomeComplete):
    try:
        return service.complete(outcome_id=outcome_id, **payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

from fastapi import Request
from services import control_crm
@router.post('/control')
def create_control(payload:OutcomeCreate,request:Request):
    user=getattr(request.state,'auth_identity',None)
    try:return control_crm.create(author=user.username if user else 'local',**payload.model_dump())
    except ValueError as exc:raise HTTPException(422,str(exc)) from exc

@router.get('/control/batches/{batch_id}')
def control_list(batch_id:int):
    try:return control_crm.listing(batch_id)
    except ValueError as exc:raise HTTPException(422,str(exc)) from exc

@router.post('/control/{outcome_id}/complete')
def control_complete(outcome_id:int,payload:OutcomeComplete):
    try:return control_crm.complete(outcome_id,**payload.model_dump())
    except ValueError as exc:raise HTTPException(422,str(exc)) from exc
