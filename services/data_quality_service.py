"""Read-only audit of actual employer observations before ML experiments."""
from collections import Counter
from datetime import date
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from database import engine
from models import ImportBatch, Employer, EmployerObservation


def _present(value):
    return value is not None and bool(str(value).strip())


def summarize(rows, snapshot_date):
    """Independent counts, without inventing completeness or a composite quality score."""
    total = len(rows)
    fields = ("inn", "name", "region_code", "okved_code", "employee_count",
              "employee_year", "sme_category", "registration_date", "annual_income", "income_year")
    coverage = {f: sum(_present(r.get(f)) for r in rows) for f in fields}
    counts = Counter("missing" if r.get("employee_count") is None else
                     "zero" if r["employee_count"] == 0 else
                     "positive" if r["employee_count"] > 0 else "invalid" for r in rows)
    known = [r for r in rows if isinstance(r.get("employee_count"), int) and r["employee_count"] > 0]
    classes = Counter("S1" if r["employee_count"] <= 15 else
                      "S2" if r["employee_count"] <= 50 else "S3" for r in known)
    issues = Counter()
    examples = []
    inn_seen = set()
    for r in rows:
        flags = []
        inn = str(r.get("inn") or "").strip()
        if not re.fullmatch(r"[0-9]{10}", inn):
            flags.append("Некорректный формат ИНН юридического лица")
        elif inn in inn_seen:
            flags.append("Повтор ИНН в загрузке")
        inn_seen.add(inn)
        region = str(r.get("region_code") or "").strip()
        if region and not re.fullmatch(r"[0-9]{2}", region):
            flags.append("Необычный формат кода региона")
        okved = str(r.get("okved_code") or "").strip()
        if okved and not re.fullmatch(r"[0-9]{2}(?:\.[0-9]{1,2}){0,2}", okved):
            flags.append("Необычный формат ОКВЭД")
        count, year = r.get("employee_count"), r.get("employee_year")
        if count is not None and (not isinstance(count, int) or count < 0):
            flags.append("Некорректная численность")
        if (count is None) != (year is None):
            flags.append("Несогласованные численность и отчетный год")
        if year is not None and (not isinstance(year, int) or year < 1900 or year > snapshot_date.year):
            flags.append("Отчетный год численности вне ожидаемого периода")
        income, income_year = r.get("annual_income"), r.get("income_year")
        if (income is None) != (income_year is None):
            flags.append("Несогласованные доход и отчетный год")
        if income_year is not None and (not isinstance(income_year, int) or income_year < 1900 or income_year > snapshot_date.year):
            flags.append("Отчетный год дохода вне ожидаемого периода")
        for reason in flags:
            issues[reason] += 1
            if len(examples) < 20:
                examples.append({"inn": inn, "name": r.get("name"), "issue": reason})
    warnings = []
    if total == 0:
        warnings.append("Загрузка не содержит организаций. Обучать модель не на чем.")
    if len(known) < 30:
        warnings.append("Менее 30 организаций с положительной численностью. ML-эксперимент будет малонадежным.")
    if min((classes.get(c, 0) for c in ("S1", "S2", "S3")), default=0) < 15:
        warnings.append("Один или несколько классов S1/S2/S3 имеют менее 15 наблюдений. Оценка редких классов нестабильна.")
    if coverage["okved_code"] != total or coverage["region_code"] != total:
        warnings.append("У части организаций отсутствуют регион или ОКВЭД. Прогноз должен корректно обрабатывать пропуски.")
    if issues:
        warnings.append("Обнаружены значения для ручной проверки. Наличие формата не гарантирует достоверность сведений.")
    return {
        "total": total, "coverage": [{"field": f, "present": coverage[f],
             "missing": total - coverage[f], "share": round(coverage[f] / total, 6) if total else 0.0} for f in fields],
        "headcount": dict(counts),
        "classes": {c: classes.get(c, 0) for c in ("S1", "S2", "S3")},
        "suspicious_values": sum(issues.values()),
        "issue_types": [{"label": k, "count": v} for k, v in issues.most_common()],
        "examples": examples, "warnings": warnings,
        "note": "Диагностика только читает данные. Пропуск не равен ошибке ФНС. Проверка формата не подтверждает достоверность ИНН или ОКВЭД; состав выборки не доказывает ее репрезентативность."
    }


def audit_batch(batch_id):
    if batch_id < 1:
        raise ValueError("Некорректный номер загрузки.")
    with Session(engine) as session:
        batch = session.get(ImportBatch, batch_id)
        if batch is None:
            raise LookupError("Загрузка не найдена.")
        if batch.status != "COMPLETED":
            raise ValueError("Проверить можно только завершенную загрузку.")
        results = session.execute(select(
            Employer.inn, Employer.name, EmployerObservation.region_code,
            EmployerObservation.okved_code, EmployerObservation.employee_count,
            EmployerObservation.employee_year, EmployerObservation.sme_category,
            EmployerObservation.registration_date, EmployerObservation.annual_income,
            EmployerObservation.income_year,
        ).join(EmployerObservation, Employer.employer_id == EmployerObservation.employer_id)
         .where(EmployerObservation.batch_id == batch_id).order_by(Employer.inn)).mappings().all()
        report = summarize([dict(r) for r in results], batch.snapshot_date)
        # Primary-source coverage remains unchanged. Additional source coverage
        # uses the same date and conflict resolution as the ML readiness audit.
        from sqlalchemy import inspect
        if inspect(session.connection()).has_table('enrichment_import') and inspect(session.connection()).has_table('enrichment_record'):
            from services.enrichment_ml_service import _read
            _, observations, values, late, conflicts, _ = _read(session, batch_id)
            counts = {field: sum(key in values[int(r.employer_id)] for r in observations)
                      for field,key in [('registration_date','registration_date'),('annual_income','income'),('income_year','income')]}
            report['additional_coverage'] = [{'field': field, 'present': n, 'missing': len(observations)-n,
                'share': n/len(observations) if observations else 0} for field,n in counts.items()]
            report['additional_conflicts'] = len(conflicts)
        return {"batch_id": batch_id, "snapshot_date": batch.snapshot_date.isoformat(),
                "source_name": batch.source_name, **report}
