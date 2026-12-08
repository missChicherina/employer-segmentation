"""Controlled CSV enrichment by INN. Original FNS observations are immutable."""
import csv
import hashlib
import io
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from sqlalchemy import (Table, Column, BigInteger, Integer, String, Date, DateTime,
                        Numeric, ForeignKey, UniqueConstraint, MetaData, func, select, insert)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from database import engine
from models import Employer, EmployerObservation, ImportBatch

metadata = MetaData()
ID = BigInteger().with_variant(Integer, "sqlite")
imports_table = Table(
    "enrichment_import", metadata,
    Column("import_id", ID, primary_key=True, autoincrement=True),
    Column("batch_id", BigInteger, ForeignKey("import_batch.batch_id"), nullable=False),
    Column("source_code", String(30), nullable=False),
    Column("source_title", String(160), nullable=False),
    Column("source_snapshot_date", Date, nullable=False),
    Column("filename", String(200), nullable=False),
    Column("sha256", String(64), nullable=False),
    Column("matched_count", Integer, nullable=False),
    Column("unmatched_count", Integer, nullable=False),
    Column("created_at", DateTime(timezone=True), server_default=func.now(), nullable=False),
    UniqueConstraint("batch_id", "source_code", "sha256", name="uq_enrichment_import_file"),
)
records_table = Table(
    "enrichment_record", metadata,
    Column("record_id", ID, primary_key=True, autoincrement=True),
    Column("import_id", BigInteger, ForeignKey("enrichment_import.import_id"), nullable=False),
    Column("employer_id", BigInteger, ForeignKey("employer.employer_id"), nullable=False),
    Column("registration_date", Date),
    Column("annual_income", Numeric(18, 2)),
    Column("income_year", Integer),
    UniqueConstraint("import_id", "employer_id", name="uq_enrichment_import_employer"),
)
ALLOWED_SOURCES = {"EGRUL", "GIR_BO", "OTHER_DOCUMENTED"}
REQUIRED = {"inn"}
COLUMNS = {"inn", "registration_date", "annual_income", "income_year"}
LIMIT_BYTES = 2 * 1024 * 1024
LIMIT_ROWS = 5000


def parse_csv(content: bytes):
    if len(content) > LIMIT_BYTES:
        raise ValueError("Размер CSV превышает 2 МБ.")
    try:
        plain = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("Нужен CSV в кодировке UTF-8.") from exc
    if not plain.strip():
        raise ValueError("CSV пуст.")
    first = plain.splitlines()[0]
    delimiter = ";" if first.count(";") > first.count(",") else ","
    reader = csv.DictReader(io.StringIO(plain, newline=""), delimiter=delimiter)
    headings = reader.fieldnames or []
    if len(headings) != len(set(headings)) or not REQUIRED.issubset(headings) or not set(headings).issubset(COLUMNS):
        raise ValueError("Заголовок CSV должен содержать inn и только разрешенные поля registration_date, annual_income, income_year.")
    rows = []
    seen = set()
    for index, raw in enumerate(reader, start=2):
        if len(rows) >= LIMIT_ROWS:
            raise ValueError("Допускается не более 5000 строк.")
        if None in raw or any(k is None for k in raw):
            raise ValueError(f"Строка {index}: некорректное число полей.")
        value = {k: (v or "").strip() for k,v in raw.items()}
        inn = value["inn"]
        if not re.fullmatch(r"\d{10}", inn):
            raise ValueError(f"Строка {index}: ИНН юридического лица должен содержать 10 цифр.")
        if inn in seen:
            raise ValueError(f"Строка {index}: повторный ИНН {inn}.")
        seen.add(inn)
        registered = None
        if value.get("registration_date"):
            try:
                registered = date.fromisoformat(value["registration_date"])
            except ValueError as exc:
                raise ValueError(f"Строка {index}: дата регистрации должна иметь формат ГГГГ-ММ-ДД.") from exc
        money = None
        if value.get("annual_income"):
            try:
                money = Decimal(value["annual_income"])
            except InvalidOperation as exc:
                raise ValueError(f"Строка {index}: неверный годовой доход.") from exc
            if not money.is_finite() or money < 0 or money > Decimal("9999999999999999.99") or money.as_tuple().exponent < -2:
                raise ValueError(f"Строка {index}: некорректный доход или точность более двух знаков.")
        year = None
        if value.get("income_year"):
            try:
                year = int(value["income_year"])
            except ValueError as exc:
                raise ValueError(f"Строка {index}: неверный год дохода.") from exc
            if not 1900 <= year <= date.today().year:
                raise ValueError(f"Строка {index}: год дохода вне допустимого диапазона.")
        if (money is None) != (year is None):
            raise ValueError(f"Строка {index}: годовой доход и его год указываются вместе.")
        if registered is None and money is None:
            raise ValueError(f"Строка {index}: отсутствуют сведения для обогащения.")
        rows.append({"inn": inn, "registration_date": registered,
                     "annual_income": money, "income_year": year})
    if not rows:
        raise ValueError("В CSV нет записей.")
    return rows


def _validate_source(batch_id, source_code, source_title, source_snapshot_date, filename):
    if batch_id <= 0 or source_code not in ALLOWED_SOURCES:
        raise ValueError("Некорректная загрузка или источник.")
    if not source_title.strip() or len(source_title.strip()) > 160:
        raise ValueError("Укажи название документа или выгрузки, до 160 символов.")
    if source_snapshot_date > date.today():
        raise ValueError("Дата исходного документа не может быть в будущем.")
    if not filename.lower().endswith(".csv") or len(filename) > 200:
        raise ValueError("Выбери CSV с коротким именем.")


def _matches(session, batch_id, inns):
    found = session.execute(
        select(Employer.inn, Employer.employer_id)
        .join(EmployerObservation, EmployerObservation.employer_id == Employer.employer_id)
        .where(EmployerObservation.batch_id == batch_id, Employer.inn.in_(inns))
    ).all()
    return {inn: employer_id for inn, employer_id in found}


def process_csv(*, batch_id: int, source_code: str, source_title: str,
                source_snapshot_date: date, filename: str, content: bytes, dry_run: bool):
    filename = filename.replace("\\", "/").split("/")[-1]
    _validate_source(batch_id, source_code, source_title, source_snapshot_date, filename)
    rows = parse_csv(content)
    fingerprint = hashlib.sha256(content).hexdigest()
    with Session(engine) as session:
        batch = session.get(ImportBatch, batch_id)
        if batch is None or batch.status != "COMPLETED":
            raise ValueError("Выбери существующую завершенную загрузку.")
        matches = _matches(session, batch_id, [row["inn"] for row in rows])
        for row in rows:
            if row["registration_date"] is not None and row["registration_date"] > source_snapshot_date:
                raise ValueError("Дата регистрации в файле позже даты указанного документа.")
            if row["income_year"] is not None and row["income_year"] > source_snapshot_date.year:
                raise ValueError("Год дохода в файле позже года документа.")
        matched = [r for r in rows if r["inn"] in matches]
        not_matched = [r["inn"] for r in rows if r["inn"] not in matches]
        if not matched:
            raise ValueError("Ни один ИНН не найден в выбранной загрузке. Сохранение невозможно.")
        existing = session.execute(select(imports_table.c.import_id).where(
            imports_table.c.batch_id == batch_id,
            imports_table.c.source_code == source_code,
            imports_table.c.sha256 == fingerprint)).first()
        if existing and not dry_run:
            raise ValueError("Этот файл для выбранной загрузки и источника уже был сохранен.")
        output = {
            "batch_id": batch_id, "source_code": source_code,
            "source_title": source_title.strip(),
            "source_snapshot_date": source_snapshot_date.isoformat(),
            "batch_snapshot_date": batch.snapshot_date.isoformat(),
            "file_rows": len(rows), "matched": len(matched), "unmatched": len(not_matched),
            "unmatched_inn_examples": not_matched[:5],
            "registration_dates": sum(r["registration_date"] is not None for r in matched),
            "income_values": sum(r["annual_income"] is not None for r in matched),
            "same_file_saved": bool(existing), "sha256": fingerprint,
            "eligible_by_source_date": source_snapshot_date <= batch.snapshot_date,
            "note": "Сопоставление проверяет только ИНН. Название источника вводится пользователем и не подтверждает подлинность файла. "
                    "Данные сохраняются отдельно от ФНС и не поступают автоматически в ML. "
                    "Для будущего обучения требуется проверить дату доступности каждого признака.",
        }
        if dry_run:
            output["saved"] = False
            return output
        if source_snapshot_date > batch.snapshot_date:
            # Storage is fine; explicitly mark as unavailable for past-snapshot ML.
            output["note"] += " Источник датирован позже выбранного среза: использовать его в историческом прогнозе нельзя."
        result = session.execute(insert(imports_table).values(
            batch_id=batch_id, source_code=source_code, source_title=source_title.strip(),
            source_snapshot_date=source_snapshot_date, filename=filename,
            sha256=fingerprint, matched_count=len(matched), unmatched_count=len(not_matched)
        ).returning(imports_table.c.import_id))
        import_id = result.scalar_one()
        session.execute(insert(records_table), [
            {"import_id": import_id, "employer_id": matches[r["inn"]],
             "registration_date": r["registration_date"],
             "annual_income": r["annual_income"], "income_year": r["income_year"]}
            for r in matched
        ])
        session.commit()
        output["saved"] = True
        output["import_id"] = import_id
        return output


def list_enrichment_imports(batch_id: int):
    with Session(engine) as session:
        rows = session.execute(select(imports_table).where(
            imports_table.c.batch_id == batch_id).order_by(imports_table.c.import_id.desc()).limit(50)).mappings().all()
        return {"imports": [{
            "import_id": r["import_id"], "batch_id": r["batch_id"], "source_code": r["source_code"],
            "source_title": r["source_title"],
            "source_snapshot_date": r["source_snapshot_date"].isoformat(),
            "matched": r["matched_count"], "unmatched": r["unmatched_count"],
            "created_at": r["created_at"].isoformat() if r["created_at"] else None
        } for r in rows]}


def copy_import_to_batch(import_id: int, target_batch_id: int, author: str):
    """Explicit correction; retain original import for reproducibility."""
    from services.rc3_audit_records import EnrichmentCopy
    from sqlalchemy import inspect
    with Session(engine) as session:
        if not inspect(session.connection()).has_table(EnrichmentCopy.__tablename__):
            raise ValueError('Не установлена миграция RC3.')
        source = session.execute(select(imports_table).where(imports_table.c.import_id == import_id)).mappings().first()
        target = session.get(ImportBatch, target_batch_id)
        if source is None or target is None or target.status != 'COMPLETED':
            raise ValueError('Импорт или завершенная целевая загрузка не найдены.')
        if source['batch_id'] == target_batch_id or source['source_snapshot_date'] > target.snapshot_date:
            raise ValueError('Выберите другой срез, не ранее даты документа.')
        if source['unmatched_count']:
            raise ValueError('Исходный импорт неполный: повторно загрузите первоначальный CSV.')
        rows = session.execute(select(records_table).where(records_table.c.import_id == import_id)).mappings().all()
        members = set(session.scalars(select(EmployerObservation.employer_id).where(EmployerObservation.batch_id == target_batch_id)))
        if not rows or len(rows) != source['matched_count'] or any(r['employer_id'] not in members for r in rows):
            raise ValueError('Состав исходного импорта не полностью совпадает с целевой загрузкой.')
        existing = session.execute(select(imports_table.c.import_id).where(imports_table.c.batch_id == target_batch_id,
            imports_table.c.sha256 == source['sha256'], imports_table.c.source_code == source['source_code'])).scalar_one_or_none()
        if existing is not None:
            raise ValueError('Этот источник уже сохранен в целевой загрузке.')
        metadata_values = {k:source[k] for k in ('source_code','source_title','source_snapshot_date','filename','sha256','matched_count','unmatched_count')}
        new_id = session.execute(insert(imports_table).values(batch_id=target_batch_id, **metadata_values).returning(imports_table.c.import_id)).scalar_one()
        session.execute(insert(records_table), [dict(import_id=new_id, **{k:r[k] for k in ('employer_id','registration_date','annual_income','income_year')}) for r in rows])
        session.add(EnrichmentCopy(original_import_id=import_id,new_import_id=new_id,target_batch_id=target_batch_id,author=author))
        session.commit()
        return {'import_id':new_id, 'original_import_id':import_id, 'batch_id':target_batch_id, 'matched':len(rows)}
