"""Two-stage CSV intake for historical, user-verified CRM outcomes."""
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from services import outcome_csv_service as service

router=APIRouter(prefix='/api/outcome-csv',tags=['outcome-csv'])

@router.post('/import')
def upload(batch_id:int=Form(...), dry_run:bool=Form(True),
           is_demo:bool=Form(False), confirmed_real:bool=Form(False),
           file:UploadFile=File(...)):
    if not dry_run and not is_demo and not confirmed_real:
        raise HTTPException(status_code=422,detail="Для сохранения реальных данных требуется явное подтверждение.")
    if not dry_run and is_demo and confirmed_real:
        raise HTTPException(status_code=422,detail="Выбери только один режим импорта.")
    content=file.file.read(service.MAX_BYTES+1)
    try:
        return service.process_csv(batch_id=batch_id,filename=file.filename or '',
                                   content=content,dry_run=dry_run,is_demo=is_demo)
    except ValueError as exc:
        raise HTTPException(status_code=422,detail=str(exc)) from exc

@router.get('/audit')
def list_audit(batch_id:int):
    try:
        return service.audit_history(batch_id)
    except ValueError as exc:
        raise HTTPException(status_code=422,detail=str(exc)) from exc
