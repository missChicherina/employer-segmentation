"""Confirmed outreach outcomes, independent of FNS and ML predictions.

The app records user-entered facts, never simulates bank outcomes. Each
observation is bound to a specific FNS batch to audit feature availability.
"""
import re
from datetime import date
from sqlalchemy import (Table, Column, BigInteger, Integer, String, Date, DateTime,
                        ForeignKey, MetaData, UniqueConstraint, select, insert, update, func, or_, exists, Boolean, false)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from database import engine
from models import Employer, EmployerObservation, ImportBatch

metadata = MetaData()
ID = BigInteger().with_variant(Integer, 'sqlite')
# V33. Store audit metadata only. The source file is never stored again.
import_audit_table = Table(
    'outcome_import_audit', metadata,
    Column('import_id', ID, primary_key=True, autoincrement=True),
    Column('batch_id', BigInteger, ForeignKey('import_batch.batch_id'), nullable=False),
    Column('sha256', String(64), nullable=False),
    Column('is_demo', Boolean, nullable=False, server_default=false()),
    Column('record_count', Integer, nullable=False),
    Column('b2b_count', Integer, nullable=False),
    Column('payroll_count', Integer, nullable=False),
    Column('pending_count', Integer, nullable=False),
    Column('won_count', Integer, nullable=False),
    Column('lost_count', Integer, nullable=False),
    Column('late_snapshot_count', Integer, nullable=False),
    Column('created_at', DateTime(timezone=True), server_default=func.now(), nullable=False),
    UniqueConstraint('batch_id', 'sha256', name='uq_outcome_import_audit_hash'),
)
outcome_table = Table(
    'business_outcome', metadata,
    Column('outcome_id', ID, primary_key=True, autoincrement=True),
    Column('batch_id', BigInteger, ForeignKey('import_batch.batch_id'), nullable=False),
    Column('employer_id', BigInteger, ForeignKey('employer.employer_id'), nullable=False),
    Column('import_id', BigInteger, ForeignKey('outcome_import_audit.import_id')),
    Column('scenario', String(16), nullable=False),
    Column('contact_date', Date, nullable=False),
    Column('status', String(16), nullable=False),
    Column('result_date', Date),
    Column('document_ref', String(200), nullable=False),
    Column('result_document_ref', String(200)),
    Column('created_at', DateTime(timezone=True), server_default=func.now(), nullable=False),
    UniqueConstraint('batch_id','employer_id','scenario','contact_date', name='uq_business_outcome'),
)
# V35/V36. Consistent filtering for all training-readiness reports.
# Manual entries have no import_id. Imported records must be explicitly
# reviewed and must never originate from a demo package.
source_review_table = Table(
    'outcome_source_review', metadata,
    Column('import_id', BigInteger, ForeignKey('outcome_import_audit.import_id'), primary_key=True),
    Column('decision', String(16), nullable=False),
    Column('evidence_ref', String(200), nullable=False),
    Column('reviewed_at', DateTime(timezone=True), server_default=func.now(), nullable=False),
    Column('reviewed_by', String(100)),
    Column('reviewer_role', String(16)),
)
def non_demo_outcome():
    """SQL criterion: manual events or reviewed non-demo imported events.

    This is an eligibility filter, NOT external verification of bank outcomes.
    The separate temporal and evidence checks remain mandatory.
    """
    eligible_import = exists(
        select(1).select_from(
            import_audit_table.join(
                source_review_table,
                source_review_table.c.import_id == import_audit_table.c.import_id,
            )
        ).where(
            import_audit_table.c.import_id == outcome_table.c.import_id,
            import_audit_table.c.is_demo.is_(False),
            source_review_table.c.decision == 'REVIEWED',
        )
    )
    return or_(outcome_table.c.import_id.is_(None), eligible_import)


SCENARIOS = {'B2B', 'PAYROLL'}
STATUSES = {'CONTACTED', 'WON', 'LOST'}


def validate(data):
    if data['batch_id'] <= 0 or data['scenario'] not in SCENARIOS or data['status'] not in STATUSES:
        raise ValueError('Некорректная загрузка, направление или результат обращения.')
    if not re.fullmatch(r'\d{10}', data['inn']):
        raise ValueError('Нужен 10-значный ИНН юридического лица.')
    if data['contact_date'] > date.today():
        raise ValueError('Дата обращения не может находиться в будущем.')
    if data['status'] == 'CONTACTED' and data['result_date'] is not None:
        raise ValueError('Для незавершенного обращения дата результата не указывается.')
    if data['status'] in {'WON','LOST'} and data['result_date'] is None:
        raise ValueError('Для подтвержденного исхода укажи дату результата.')
    if data['result_date'] is not None and not data['contact_date'] <= data['result_date'] <= date.today():
        raise ValueError('Дата результата должна находиться между датой обращения и сегодняшним днем.')
    if not 3 <= len(data['document_ref'].strip()) <= 200:
        raise ValueError('Укажи ссылку на реальный внутренний документ или учетную запись (3–200 символов).')


def save(*, batch_id: int, inn: str, scenario: str, contact_date: date,
         status: str, result_date: date | None, document_ref: str):
    values = dict(batch_id=batch_id, inn=inn.strip(), scenario=scenario,
                  contact_date=contact_date, status=status, result_date=result_date,
                  document_ref=document_ref.strip())
    validate(values)
    with Session(engine) as session:
        batch = session.get(ImportBatch, batch_id)
        if batch is None or batch.status != 'COMPLETED':
            raise ValueError('Выбери завершенную загрузку ФНС.')
        identity = session.execute(
            select(Employer.employer_id, Employer.name)
            .join(EmployerObservation, EmployerObservation.employer_id == Employer.employer_id)
            .where(EmployerObservation.batch_id == batch_id, Employer.inn == values['inn'])
        ).first()
        if identity is None:
            raise ValueError('ИНН отсутствует в выбранной загрузке.')
        eligible = batch.snapshot_date <= contact_date
        if session.execute(select(outcome_table.c.outcome_id).where(
            outcome_table.c.batch_id == batch_id,
            outcome_table.c.employer_id == identity.employer_id,
            outcome_table.c.scenario == scenario,
            outcome_table.c.contact_date == contact_date,
        )).first():
            raise ValueError('Обращение по этому ИНН, направлению и дате уже сохранено.')
        try:
            result = session.execute(insert(outcome_table).values(
                batch_id=batch_id, employer_id=identity.employer_id, scenario=scenario,
                contact_date=contact_date, status=status, result_date=result_date,
                document_ref=values['document_ref'],
                result_document_ref=values['document_ref'] if status in {'WON','LOST'} else None,
            ).returning(outcome_table.c.outcome_id))
            outcome_id = result.scalar_one()
            session.commit()
        except IntegrityError as exc:
            session.rollback()
            raise ValueError('Повторная запись обращения.') from exc
        return {'outcome_id':outcome_id, 'inn':inn, 'name':identity.name,
                'scenario':scenario,'status':status,'feature_snapshot_precedes_contact':eligible,
                'note': ('Срез ФНС не позже обращения. Требуется отдельная проверка доступности признаков.' if eligible
                         else 'Срез ФНС позже обращения. Запись нельзя брать для ML с признаками этого среза.'),
                'source_is_user_reported': True}


def report(batch_id: int):
    if batch_id <= 0:
        raise ValueError('Номер загрузки должен быть положительным.')
    with Session(engine) as session:
        batch = session.get(ImportBatch, batch_id)
        if batch is None or batch.status != 'COMPLETED':
            raise ValueError('Выбери завершенную загрузку.')
        records = session.execute(select(
            outcome_table.c.outcome_id, Employer.inn, Employer.name,
            outcome_table.c.scenario, outcome_table.c.contact_date,
            outcome_table.c.status, outcome_table.c.result_date,
            outcome_table.c.document_ref, outcome_table.c.result_document_ref,
            import_audit_table.c.is_demo,
        ).outerjoin(import_audit_table, import_audit_table.c.import_id == outcome_table.c.import_id)
         .join(Employer, Employer.employer_id == outcome_table.c.employer_id)
         .where(outcome_table.c.batch_id == batch_id)
         .order_by(outcome_table.c.outcome_id.desc()).limit(1000)).all()
        totals = {s:{'CONTACTED':0,'WON':0,'LOST':0,'eligible_labeled':0,'demo':0} for s in sorted(SCENARIOS)}
        displayed = {s:{'CONTACTED':0,'WON':0,'LOST':0,'demo':0} for s in sorted(SCENARIOS)}
        out = []
        for r in records:
            displayed[r.scenario][r.status] += 1
            displayed[r.scenario]['demo'] += int(bool(r.is_demo))
            if r.is_demo:
                totals[r.scenario]['demo'] += 1
            else:
                totals[r.scenario][r.status] += 1
            eligible = batch.snapshot_date <= r.contact_date
            if eligible and not r.is_demo and r.status in {'WON','LOST'}:
                totals[r.scenario]['eligible_labeled'] += 1
            out.append(dict(outcome_id=r.outcome_id,inn=r.inn,name=r.name,
                            scenario=r.scenario,contact_date=r.contact_date.isoformat(),
                            status=r.status,result_date=r.result_date.isoformat() if r.result_date else None,
                            document_ref=r.document_ref,result_document_ref=r.result_document_ref,
                            feature_snapshot_precedes_contact=eligible,is_demo=bool(r.is_demo)))
        return {'batch_id':batch_id,'snapshot_date':batch.snapshot_date.isoformat(),
                'rows':out,'by_scenario':totals,'displayed_by_scenario':displayed,'display_limit':1000,
                'note':'Показаны максимум 1000 последних записей. Метки введены пользователем и не подтверждаются системой. Для обучения нужны достаточная история, оба типа исходов, проверка происхождения и временное разделение. Количество отражает показанные записи.'}


def complete(*, outcome_id: int, status: str, result_date: date, document_ref: str):
    """One-way transition. Keep the original contact evidence unchanged."""
    if outcome_id <= 0 or status not in {'WON','LOST'}:
        raise ValueError('Укажи обращение и подтвержденный итог WON или LOST.')
    if not 3 <= len(document_ref.strip()) <= 200:
        raise ValueError('Укажи документ, подтверждающий результат.')
    with Session(engine) as session:
        old = session.execute(select(outcome_table).where(
            outcome_table.c.outcome_id == outcome_id).with_for_update()).mappings().first()
        if old is None:
            raise ValueError('Обращение не найдено.')
        if old['status'] != 'CONTACTED':
            raise ValueError('Результат уже зафиксирован, повторное изменение запрещено.')
        if not old['contact_date'] <= result_date <= date.today():
            raise ValueError('Дата итога должна быть не ранее обращения и не позже текущей даты.')
        # SQL condition also guards against concurrent changes.
        result = session.execute(update(outcome_table).where(
            outcome_table.c.outcome_id == outcome_id,
            outcome_table.c.status == 'CONTACTED').values(
                status=status, result_date=result_date, result_document_ref=document_ref.strip()))
        if result.rowcount != 1:
            raise ValueError('Статус обращения изменился, повтори запрос.')
        session.commit()
        return {'outcome_id':outcome_id, 'status':status,
                'result_date':result_date.isoformat(), 'updated':True}
