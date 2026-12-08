"""Two-stage CSV intake for historical, user-verified CRM outcomes."""
from fastapi import APIRouter, File, Form, HTTPException, UploadFile, Request
from services import outcome_csv_service as service
from pydantic import BaseModel, Field

router=APIRouter(prefix='/api/outcome-csv',tags=['outcome-csv'])

@router.post('/import')
def upload(batch_id:int=Form(...), dry_run:bool=Form(True),
           is_demo:bool=Form(False), confirmed_real:bool=Form(False),
           file:UploadFile=File(...)):
    if not dry_run and ((not is_demo and not confirmed_real) or (is_demo and confirmed_real)):
        raise HTTPException(status_code=422, detail='Укажи учебный режим или явное подтверждение реального источника.')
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


@router.get('/import-policy')
def import_policy():
    return {'version':37,'real_requires_confirmation':True,'demo_excluded_from_ml':True}


class ReviewBody(BaseModel):
    batch_id: int = Field(gt=0)
    decision: str
    evidence_ref: str = Field(min_length=5,max_length=200)


@router.post('/audit/{import_id}/review')
def review(import_id:int, body:ReviewBody, request:Request):
    identity=getattr(request.state,'auth_identity',None)
    if identity is not None and identity.role!='admin':
        raise HTTPException(status_code=403,detail='Недостаточно прав.')
    try:
        return service.review_import(batch_id=body.batch_id,import_id=import_id,
            decision=body.decision,evidence_ref=body.evidence_ref,
            reviewed_by=identity.username if identity else None,
            reviewer_role=identity.role if identity else None)
    except ValueError as exc:
        raise HTTPException(status_code=422,detail=str(exc)) from exc
