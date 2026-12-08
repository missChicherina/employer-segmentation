"""Explicit prediction recording and later comparison with published facts."""
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from services import prediction_journal_service as svc

router = APIRouter()

class SaveRequest(BaseModel):
    run_id: int = Field(gt=0)
    batch_id: int = Field(gt=0)
    inn: str = Field(pattern=r'^\d{10}$')

def _call(fn, *args):
    try:
        return fn(*args)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

@router.post('/api/prediction-journal')
def save(body: SaveRequest):
    return _call(svc.save_prediction, body.run_id, body.batch_id, body.inn)

@router.get('/api/prediction-journal')
def list_all(limit: int = Query(default=50, ge=1, le=100)):
    return _call(svc.list_predictions, limit)

@router.get('/api/prediction-journal/{journal_id}/compare/{batch_id}')
def compare(journal_id: int, batch_id: int):
    return _call(svc.compare_with_batch, journal_id, batch_id)

from fastapi import Request
@router.post('/api/prediction-journal/{journal_id}/checks/{batch_id}')
def save_check(journal_id:int,batch_id:int,request:Request):
    user=getattr(request.state,'auth_identity',None)
    return _call(svc.save_comparison,journal_id,batch_id,user.username if user else 'local')

@router.get('/api/prediction-journal/{journal_id}/checks')
def checks(journal_id:int):
    return svc.list_checks(journal_id)
