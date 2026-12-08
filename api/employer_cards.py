"""Read-only endpoint for an employer's imported snapshot."""
from fastapi import APIRouter, HTTPException, Query
from services.employer_card_service import get_employer_card

router = APIRouter()


@router.get("/api/batches/{batch_id}/employers/{inn}")
def read_employer_card(
    batch_id: int,
    inn: str,
    run_id: int | None = Query(default=None, ge=1),
):
    if batch_id < 1 or not (inn.isascii() and inn.isdecimal() and len(inn) == 10):
        raise HTTPException(status_code=422, detail="Некорректный ID загрузки или ИНН.")
    try:
        return get_employer_card(batch_id, inn, run_id)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error

# Working data are a separate revisioned layer; the imported row is never modified.
from fastapi import Request
from pydantic import BaseModel, Field, StrictBool
from services import working_records

class WorkingEdit(BaseModel):
    values: dict = Field(default_factory=dict)
    archived: StrictBool = False
    reason: str
    expected_revision: int | None = None

@router.get('/api/working-records/{batch_id}')
def current_working_records(batch_id:int):
    return working_records.list_current(batch_id)

@router.get('/api/working-records/{batch_id}/{inn}')
def working_history(batch_id:int,inn:str):
    return working_records.history(batch_id,inn)

@router.post('/api/working-records/{batch_id}/{inn}')
def write_working_record(batch_id:int,inn:str,payload:WorkingEdit,request:Request):
    user=getattr(request.state,'auth_identity',None)
    try:return working_records.write(batch_id,inn,payload.values,payload.archived,payload.reason,user.username if user else 'local',payload.expected_revision)
    except ValueError as exc:raise HTTPException(422,str(exc)) from exc
