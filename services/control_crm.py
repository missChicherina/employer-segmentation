"""Manual sandbox for CRM lifecycle tests; physically separated from business_outcome."""
from datetime import date
from sqlalchemy import select, inspect, update
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from services.rc3_audit_records import ControlOutcome
from models import Employer, EmployerObservation, ImportBatch


def _engine():
    from database import engine
    return engine


def _require(s):
    if not inspect(s.connection()).has_table(ControlOutcome.__tablename__):raise ValueError('Не установлена миграция RC3.')


def _row(r):
    return {k:getattr(r,k) for k in ('outcome_id','batch_id','inn','scenario','status','contact_date','result_date','document_ref','result_document_ref','author')}


def create(*,author,batch_id,inn,scenario,contact_date,status,result_date,document_ref):
    from services.outcome_service import validate
    values=dict(batch_id=batch_id,inn=inn.strip(),scenario=scenario,contact_date=contact_date,status=status,result_date=result_date,document_ref=document_ref.strip())
    validate(values)
    with Session(_engine()) as s:
        _require(s);batch=s.get(ImportBatch,batch_id)
        if batch is None or batch.status!='COMPLETED':raise ValueError('Выберите завершенную загрузку.')
        if not s.scalar(select(Employer.employer_id).join(EmployerObservation,Employer.employer_id==EmployerObservation.employer_id).where(Employer.inn==values['inn'],EmployerObservation.batch_id==batch_id)):raise ValueError('ИНН отсутствует в выбранной загрузке.')
        if contact_date<batch.snapshot_date:raise ValueError('Дата обращения раньше выбранного среза.')
        r=ControlOutcome(**values,author=author,result_document_ref=values['document_ref'] if status!='CONTACTED' else None);s.add(r)
        try:s.flush();result=_row(r);s.commit();return result
        except IntegrityError as exc:s.rollback();raise ValueError('Такое контрольное обращение уже существует.') from exc


def complete(outcome_id,status,result_date,document_ref):
    if status not in {'WON','LOST'} or not 3<=len(document_ref.strip())<=200:raise ValueError('Укажите итог и документ-основание.')
    with Session(_engine()) as s,s.begin():
        _require(s);r=s.get(ControlOutcome,outcome_id,with_for_update=True)
        if r is None or r.status!='CONTACTED':raise ValueError('Обращение отсутствует или уже завершено.')
        if not r.contact_date<=result_date<=date.today():raise ValueError('Некорректная дата результата.')
        res=s.execute(update(ControlOutcome).where(ControlOutcome.outcome_id==outcome_id,ControlOutcome.status=='CONTACTED').values(status=status,result_date=result_date,result_document_ref=document_ref.strip()))
        if res.rowcount!=1:raise ValueError('Обращение уже изменено.')
        s.refresh(r);return _row(r)


def listing(batch_id):
    with Session(_engine()) as s:
        _require(s)
        return [_row(r) for r in s.scalars(select(ControlOutcome).where(ControlOutcome.batch_id==batch_id).order_by(ControlOutcome.outcome_id.desc()).limit(1000))]
