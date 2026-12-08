"""Versioned working overlays; immutable imported facts and past analysis remain intact."""
from datetime import datetime, timezone, date
from decimal import Decimal, InvalidOperation
import re
from sqlalchemy import BigInteger, Integer, String, JSON, Boolean, DateTime, select, func, inspect
from sqlalchemy.orm import Mapped, mapped_column, Session
from services.temporal_registry import RegistryBase

class WorkingRevision(RegistryBase):
    __tablename__='rc3_working_revision'
    revision_id: Mapped[int]=mapped_column(BigInteger().with_variant(Integer,'sqlite'),primary_key=True,autoincrement=True)
    batch_id: Mapped[int]=mapped_column(BigInteger,nullable=False,index=True)
    inn: Mapped[str]=mapped_column(String(10),nullable=False,index=True)
    values: Mapped[dict]=mapped_column(JSON,nullable=False)
    archived: Mapped[bool]=mapped_column(Boolean,nullable=False,default=False)
    author: Mapped[str]=mapped_column(String(100),nullable=False)
    reason: Mapped[str]=mapped_column(String(250),nullable=False)
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False,default=lambda:datetime.now(timezone.utc))


def _engine():
    from database import engine
    return engine


def _dict(r):
    return {'revision_id':r.revision_id,'batch_id':r.batch_id,'inn':r.inn,'values':r.values,'archived':r.archived,'author':r.author,'reason':r.reason,'created_at':r.created_at.isoformat()}


def list_current(batch_id):
    with Session(_engine()) as s:
        if not inspect(s.connection()).has_table(WorkingRevision.__tablename__):return []
        sub=select(func.max(WorkingRevision.revision_id)).where(WorkingRevision.batch_id==batch_id).group_by(WorkingRevision.inn)
        return [_dict(r) for r in s.scalars(select(WorkingRevision).where(WorkingRevision.revision_id.in_(sub))).all()]


def write(batch_id,inn,values,archived,reason,author,expected_revision=None):
    from models import Employer, EmployerObservation, ImportBatch
    if not re.fullmatch(r'[0-9]{10}',inn) or not 3<=len(reason.strip())<=250:raise ValueError('Укажите корректные ИНН и причину изменения (3–250 символов).')
    with Session(_engine()) as s,s.begin():
        if not inspect(s.connection()).has_table(WorkingRevision.__tablename__):raise ValueError('Не установлена миграция RC3.')
        batch=s.get(ImportBatch,batch_id)
        if batch is None or batch.status!='COMPLETED':raise ValueError('Завершенная загрузка не найдена.')
        obs=s.execute(select(Employer,EmployerObservation).join(EmployerObservation,Employer.employer_id==EmployerObservation.employer_id).where(Employer.inn==inn,EmployerObservation.batch_id==batch_id).with_for_update()).first()
        if obs is None:raise ValueError('Работодатель отсутствует в загрузке.')
        latest=s.scalar(select(WorkingRevision).where(WorkingRevision.batch_id==batch_id,WorkingRevision.inn==inn).order_by(WorkingRevision.revision_id.desc()).limit(1))
        if (latest.revision_id if latest else None)!=expected_revision:raise ValueError('Карточка изменилась. Откройте ее заново.')
        employer,observation=obs
        allowed={'name','region_code','okved_code','employee_count','employee_year','sme_category','registration_date','annual_income','income_year'}
        if set(values)-allowed:raise ValueError('Неизвестные поля карточки.')
        merged={**(latest.values if latest else {}),**values}
        effective={k:(employer.name if k=='name' else getattr(observation,k)) for k in allowed};effective.update(merged)
        if not isinstance(effective['name'],str) or not effective['name'].strip() or len(effective['name'])>500:raise ValueError('Название должно содержать 1–500 символов.')
        for k,pattern in [('region_code',r'[0-9]{2}'),('okved_code',r'[0-9]{2}(?:\.[0-9]{1,2}){0,2}')]:
            v=effective[k]
            if v is not None and (not isinstance(v,str) or not re.fullmatch(pattern,v)):raise ValueError('Некорректный регион или ОКВЭД.')
        if effective['sme_category'] not in {'MICRO','SMALL','MEDIUM'}:raise ValueError('Некорректная категория МСП.')
        for val,year in [('employee_count','employee_year'),('annual_income','income_year')]:
            v,y=effective[val],effective[year]
            if (v is None)!=(y is None) or y is not None and (type(y)!=int or not 1900<=y<=batch.snapshot_date.year):raise ValueError('Показатель и отчетный год должны быть согласованы.')
            if v is not None:
                if val=='employee_count' and (type(v)!=int or not 0<=v<=2147483647):raise ValueError('Некорректная численность.')
                if val=='annual_income':
                    try:d=Decimal(str(v))
                    except InvalidOperation as exc:raise ValueError('Некорректный доход.') from exc
                    if not d.is_finite() or not 0<=d<=Decimal('9999999999999999.99') or d.as_tuple().exponent< -2:raise ValueError('Некорректный доход.')
                    if val in merged:merged[val]=str(d)
        reg=effective['registration_date']
        if reg is not None:
            try:r=reg if isinstance(reg,date) else date.fromisoformat(reg)
            except (TypeError,ValueError) as exc:raise ValueError('Некорректная дата регистрации.') from exc
            if r>batch.snapshot_date:raise ValueError('Дата регистрации позже среза.')
            if 'registration_date' in merged:merged['registration_date']=r.isoformat()
        revision=WorkingRevision(batch_id=batch_id,inn=inn,values=merged,archived=archived,author=author,reason=reason.strip());s.add(revision);s.flush();return _dict(revision)


def history(batch_id,inn):
    with Session(_engine()) as s:
        if not inspect(s.connection()).has_table(WorkingRevision.__tablename__):return []
        return [_dict(r) for r in s.scalars(select(WorkingRevision).where(WorkingRevision.batch_id==batch_id,WorkingRevision.inn==inn).order_by(WorkingRevision.revision_id.desc()).limit(50))]
