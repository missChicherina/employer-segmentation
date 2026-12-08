"""Read-only source catalog and cross-snapshot availability checks."""
from fastapi import APIRouter, HTTPException, Query
from services import history_audit_service as service

router = APIRouter(prefix='/api/history-audit', tags=['history-audit'])

@router.get('/sources')
def sources():
    return service.source_catalog()

@router.get('/compare')
def compare(earlier_id: int = Query(gt=0), later_id: int = Query(gt=0)):
    try:
        return service.compare_batches(earlier_id, later_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get('/employer/{inn}')
def employer_history(inn: str):
    try:
        return service.employer_timeline(inn)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
