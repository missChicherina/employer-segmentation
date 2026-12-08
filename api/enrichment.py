"""Explicitly approved CSV enrichment of an existing observation batch."""
from datetime import date
from fastapi import APIRouter, File, Form, HTTPException, UploadFile, Query
from sqlalchemy.exc import IntegrityError
from services import enrichment_service as service

router = APIRouter(prefix="/api/enrichment", tags=["enrichment"])

@router.post("/csv")
def import_csv(batch_id: int = Form(...), source_code: str = Form(...),
               source_title: str = Form(...), source_snapshot_date: date = Form(...),
               dry_run: bool = Form(True), file: UploadFile = File(...)):
    content = file.file.read(service.LIMIT_BYTES + 1)
    try:
        return service.process_csv(batch_id=batch_id, source_code=source_code,
            source_title=source_title, source_snapshot_date=source_snapshot_date,
            filename=file.filename or "", content=content, dry_run=dry_run)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except IntegrityError as exc:
        raise HTTPException(status_code=409, detail="Запись об источнике уже существует или нарушена целостность данных.") from exc

@router.get("/batches/{batch_id}")
def history(batch_id: int):
    if batch_id <= 0:
        raise HTTPException(status_code=400, detail="Номер загрузки должен быть положительным.")
    return service.list_enrichment_imports(batch_id)

from fastapi import Request
@router.post('/imports/{import_id}/copy-to/{target_batch_id}')
def copy_to_batch(import_id: int, target_batch_id: int, request:Request):
    user=getattr(request.state,'auth_identity',None)
    try:
        return service.copy_import_to_batch(import_id, target_batch_id,user.username if user else 'local')
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except IntegrityError as exc:
        raise HTTPException(409, 'Источник уже сохранен или нарушена целостность.') from exc
