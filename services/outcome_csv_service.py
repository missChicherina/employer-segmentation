"""V32: validate and atomically import user-documented CRM events.

Never creates simulated outcomes or overwrites existing records.
"""
import csv
import hashlib
import io
import re
from datetime import date
from sqlalchemy import select, insert, update
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from database import engine
from models import ImportBatch, Employer, EmployerObservation
from services.outcome_service import outcome_table, import_audit_table, source_review_table, validate

MAX_BYTES = 2 * 1024 * 1024
MAX_ROWS = 1000
FIELDS = ('inn','scenario','contact_date','status','result_date','document_ref')


def parse_file(content: bytes):
    if not content or len(content) > MAX_BYTES:
        raise ValueError('CSV должен содержать данные и занимать не более 2 МБ.')
    try:
        raw = content.decode('utf-8-sig')
    except UnicodeDecodeError as exc:
        raise ValueError('Файл должен иметь кодировку UTF-8.') from exc
    if '\x00' in raw:
        raise ValueError('Недопустимый символ в CSV.')
    reader = csv.DictReader(io.StringIO(raw, newline=''), delimiter=';', strict=True)
    if reader.fieldnames is None or tuple(reader.fieldnames) != FIELDS:
        raise ValueError('Заголовки CSV должны идти в порядке: ' + ';'.join(FIELDS))
    rows = []
    keys = set()
    try:
        for number, row in enumerate(reader, start=2):
            if len(rows) >= MAX_ROWS:
                raise ValueError('В CSV допускается не более 1000 записей.')
            if None in row or any(v is None for v in row.values()):
                raise ValueError(f'Строка {number}: неправильное число колонок.')
            row = {key: val.strip() for key,val in row.items()}
            try:
                contact = date.fromisoformat(row['contact_date'])
                result = date.fromisoformat(row['result_date']) if row['result_date'] else None
            except ValueError as exc:
                raise ValueError(f'Строка {number}: неверная дата, нужен ГГГГ-ММ-ДД.') from exc
            obj = {'inn':row['inn'], 'scenario':row['scenario'], 'contact_date':contact,
                   'status':row['status'], 'result_date':result, 'document_ref':row['document_ref']}
            validate({'batch_id':1, **obj})
            key=(obj['inn'], obj['scenario'],obj['contact_date'])
            if key in keys:
                raise ValueError(f'Строка {number}: дубликат ИНН, направления и даты в CSV.')
            keys.add(key)
            rows.append(obj)
    except csv.Error as exc:
        raise ValueError('Некорректная структура CSV.') from exc
    if not rows:
        raise ValueError('В CSV нет записей.')
    return rows


def process_csv(*,batch_id:int, filename:str, content:bytes, dry_run:bool, is_demo:bool=False):
    if batch_id <= 0 or not filename.lower().endswith('.csv'):
        raise ValueError('Укажи завершенную загрузку и CSV-файл.')
    rows = parse_file(content)
    if not is_demo and any(
        marker in r['document_ref'].upper()
        for r in rows for marker in ('УЧЕБ', 'DEMO', 'SYNTHETIC', 'ТЕСТОВЫЙ_ПРИМЕР', 'DATA03_')
    ):
        raise ValueError('Обнаружены признаки учебного CSV; такой импорт допускается только в учебном режиме.')
    digest = hashlib.sha256(content).hexdigest()
    with Session(engine) as session:
        batch=session.get(ImportBatch,batch_id)
        if batch is None or batch.status != 'COMPLETED':
            raise ValueError('Выбери завершенную загрузку.')
        inns={r['inn'] for r in rows}
        found=session.execute(select(Employer.inn,Employer.employer_id)
          .join(EmployerObservation,EmployerObservation.employer_id==Employer.employer_id)
          .where(EmployerObservation.batch_id==batch_id, Employer.inn.in_(inns))).all()
        id_map={inn:emp_id for inn,emp_id in found}
        missing=sorted(inns-id_map.keys())
        if missing:
            raise ValueError(f'{len(missing)} ИНН отсутствуют в выбранной загрузке. Пример: {missing[0]}. Запись отменена.')
        existing=session.execute(select(outcome_table.c.employer_id,outcome_table.c.scenario,
              outcome_table.c.contact_date).where(outcome_table.c.batch_id==batch_id,
              outcome_table.c.employer_id.in_(set(id_map.values())))).all()
        keys={(emp,scenario,contact) for emp,scenario,contact in existing}
        overlap=[r for r in rows if (id_map[r['inn']],r['scenario'],r['contact_date']) in keys]
        if overlap:
            raise ValueError(f'{len(overlap)} обращений уже сохранены в журнале. Повторный импорт отменен.')
        invalid_snapshot=sum(batch.snapshot_date>r['contact_date'] for r in rows)
        counts={name:sum(r['scenario']==name for r in rows) for name in ('B2B','PAYROLL')}
        statuses={name:sum(r['status']==name for r in rows) for name in ('CONTACTED','WON','LOST')}
        result={'batch_id':batch_id,'filename':filename,'rows':len(rows),'matched':len(rows),
                'scenarios':counts,'statuses':statuses,'snapshot_later_than_contact':invalid_snapshot,
                'dry_run':dry_run,'is_demo':is_demo,'sample_inns':[r['inn'] for r in rows[:5]],
                'source_is_user_reported':True,
                'note':'Значения и документы введены пользователем; подлинность исходов не подтверждена автоматически.'}
        existing_file=session.execute(select(import_audit_table.c.import_id).where(
            import_audit_table.c.batch_id==batch_id,
            import_audit_table.c.sha256==digest)).first()
        if existing_file:
            raise ValueError('Этот CSV уже импортирован в выбранную загрузку (совпадает SHA-256).')
        if dry_run:
            return result
        try:
            audit_id=session.execute(insert(import_audit_table).values(
                batch_id=batch_id,sha256=digest,record_count=len(rows),is_demo=is_demo,
                b2b_count=counts['B2B'],payroll_count=counts['PAYROLL'],
                pending_count=statuses['CONTACTED'],won_count=statuses['WON'],
                lost_count=statuses['LOST'],late_snapshot_count=invalid_snapshot
            ).returning(import_audit_table.c.import_id)).scalar_one()
            session.execute(insert(outcome_table), [dict(
                import_id=audit_id,
                batch_id=batch_id,employer_id=id_map[r['inn']],scenario=r['scenario'],
                contact_date=r['contact_date'],status=r['status'],result_date=r['result_date'],
                document_ref=r['document_ref'],
                result_document_ref=r['document_ref'] if r['status'] in ('WON','LOST') else None)
                for r in rows])
            session.commit()
        except IntegrityError as exc:
            session.rollback()
            raise ValueError('При сохранении обнаружены повторные записи. Вся операция отменена.') from exc
        result['import_id']=audit_id
        result['saved']=len(rows)
        return result


def audit_history(batch_id: int):
    """List immutable import metadata and count its linked events, without file contents."""
    if batch_id <= 0:
        raise ValueError('Номер загрузки должен быть положительным.')
    from sqlalchemy import func
    with Session(engine) as session:
        batch = session.get(ImportBatch, batch_id)
        if batch is None or batch.status != 'COMPLETED':
            raise ValueError('Выбери завершенную загрузку ФНС.')
        linked = select(outcome_table.c.import_id, func.count().label('linked')).where(
            outcome_table.c.import_id.is_not(None)).group_by(outcome_table.c.import_id).subquery()
        rows = session.execute(select(
            import_audit_table.c.import_id,import_audit_table.c.created_at,
            import_audit_table.c.sha256,import_audit_table.c.record_count,
            import_audit_table.c.b2b_count,import_audit_table.c.payroll_count,
            import_audit_table.c.pending_count,import_audit_table.c.won_count,
            import_audit_table.c.lost_count,import_audit_table.c.late_snapshot_count,
            import_audit_table.c.is_demo,
            source_review_table.c.decision, source_review_table.c.evidence_ref,
            source_review_table.c.reviewed_at, source_review_table.c.reviewed_by,
            source_review_table.c.reviewer_role,
            linked.c.linked,
        ).outerjoin(linked,linked.c.import_id==import_audit_table.c.import_id)
         .outerjoin(source_review_table,source_review_table.c.import_id==import_audit_table.c.import_id)
         .where(import_audit_table.c.batch_id==batch_id)
         .order_by(import_audit_table.c.import_id.desc()).limit(200)).all()
        return {'batch_id':batch_id, 'imports':[
            {'import_id':r.import_id, 'created_at':r.created_at.isoformat() if r.created_at else None,
             'sha256':r.sha256,'records':r.record_count,'linked_records':r.linked or 0,
             'b2b':r.b2b_count,'payroll':r.payroll_count,'pending':r.pending_count,
             'won':r.won_count,'lost':r.lost_count,
             'snapshot_after_contact':r.late_snapshot_count,
             'is_demo':r.is_demo,'review_decision':r.decision or 'UNREVIEWED',
             'review_evidence_ref':r.evidence_ref,
             'reviewed_at':r.reviewed_at.isoformat() if r.reviewed_at else None,
             'reviewed_by':r.reviewed_by,'reviewer_role':r.reviewer_role} for r in rows],
            'limit':200,'note':'Содержимое CSV и его имя в журнале аудита не сохраняются. SHA-256 подтверждает совпадение файлов, но не подлинность банковских исходов. Ручные записи до № 33 не имеют идентификатора пакета.'}


def review_import(*, batch_id:int, import_id:int, decision:str, evidence_ref:str,
                  reviewed_by:str|None=None, reviewer_role:str|None=None):
    """Record a single immutable human source review, never a truth certificate."""
    if batch_id <= 0 or import_id <= 0 or decision not in {'REVIEWED','REJECTED'}:
        raise ValueError('Неверная загрузка, импорт или решение проверки.')
    evidence_ref = evidence_ref.strip()
    if not 5 <= len(evidence_ref) <= 200:
        raise ValueError('Нужна ссылка на документ (5–200 символов).')
    if (reviewed_by is None) != (reviewer_role is None):
        raise ValueError('Укажи проверяющего и его роль вместе.')
    if reviewed_by is not None and (reviewer_role != 'admin' or not reviewed_by.strip() or len(reviewed_by.strip()) > 100):
        raise ValueError('Проверку может подтвердить только администратор.')
    with Session(engine) as session:
        item = session.execute(select(import_audit_table).where(
            import_audit_table.c.import_id==import_id,
            import_audit_table.c.batch_id==batch_id).with_for_update()).mappings().first()
        if item is None:
            raise ValueError('Импорт не найден в выбранной загрузке.')
        if item['is_demo'] and decision=='REVIEWED':
            raise ValueError('Учебный импорт нельзя подтвердить как реальный.')
        if session.execute(select(source_review_table.c.import_id).where(
            source_review_table.c.import_id==import_id)).first():
            raise ValueError('Решение по этому импорту уже записано.')
        try:
            session.execute(insert(source_review_table).values(
                import_id=import_id,decision=decision,evidence_ref=evidence_ref,
                reviewed_by=reviewed_by.strip() if reviewed_by else None,
                reviewer_role=reviewer_role))
            session.commit()
        except IntegrityError as exc:
            session.rollback()
            raise ValueError('Решение по этому импорту уже записано.') from exc
    return {'import_id':import_id, 'batch_id':batch_id, 'decision':decision,
            'reviewed_by':reviewed_by.strip() if reviewed_by else None,
            'reviewer_role':reviewer_role,
            'note':'Документы просмотрены оператором, подлинность исходов не установлена автоматически.'}
