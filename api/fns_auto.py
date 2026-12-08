"""Official FNS publication discovery and explicit limited import."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from services import fns_auto_service as service

router = APIRouter()

class ImportRequest(BaseModel):
    limit: int = Field(default=500, ge=1, le=1000)
    expected_snapshot: str

@router.get('/api/fns-auto/latest')
def latest_fns():
    try:
        return service.latest_publication()
    except (ValueError, OSError, TimeoutError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

@router.post('/api/fns-auto/import', status_code=201)
def import_fns(payload: ImportRequest):
    try:
        return service.import_latest_sample(payload.limit, payload.expected_snapshot)
    except FileExistsError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (OSError, TimeoutError) as exc:
        raise HTTPException(status_code=502, detail=f'Ошибка доступа к архиву ФНС: {exc}') from exc
