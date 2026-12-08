"""Отбор работодателей для предварительного планирования зарплатных проектов.

Суммарная численность описывает только записи с положительной численностью.
Пропуски отделены от нулевого значения. Коммерческие прогнозы не рассчитываются.
"""
from sqlalchemy import text
from sqlalchemy.orm import Session
from database import engine
from services.selection_service import _selection

SEGMENTS = {"S1", "S2", "S3", "NO_EMPLOYEES", "MISSING_DATA"}
CATEGORIES = {"MICRO", "SMALL", "MEDIUM"}


def _validate(segment, category, min_employees, max_employees, region_code, okved_class):
    if not any(v is not None for v in (
        segment, category, min_employees, max_employees, region_code, okved_class
    )):
        raise ValueError("Укажите хотя бы один критерий отбора.")
    if segment is not None and segment not in SEGMENTS:
        raise ValueError("Неизвестный сегмент.")
    if category is not None and category not in CATEGORIES:
        raise ValueError("Неизвестная категория МСП.")
    if min_employees is not None and min_employees < 1:
        raise ValueError("Минимальная численность должна быть положительной.")
    if max_employees is not None and max_employees < 1:
        raise ValueError("Максимальная численность должна быть положительной.")
    if min_employees is not None and max_employees is not None and min_employees > max_employees:
        raise ValueError("Минимальная численность превышает максимальную.")
    for name, code in (("региона", region_code), ("ОКВЭД", okved_class)):
        if code is not None and code != "Не указан" and (
            len(code) != 2 or not code.isascii() or not code.isdecimal()
        ):
            raise ValueError(f"Код {name} должен содержать две цифры.")


def payroll_target(selection_id, *, segment=None, category=None, min_employees=None,
                   max_employees=None, region_code=None, okved_class=None, preview=True):
    _validate(segment, category, min_employees, max_employees, region_code, okved_class)
    with Session(engine) as session, session.begin():
        selection = _selection(session, selection_id)
        if selection["scenario"] != "PAYROLL":
            raise ValueError("Выберите подборку направления «Зарплатные проекты».")
        params = {"batch": selection["batch_id"], "run": selection["run_id"], "id": selection_id}
        conditions = ["o.batch_id = :batch", "sr.run_id = :run"]
        if segment is not None:
            conditions.append("(CASE WHEN sr.result_status = 'ASSIGNED' THEN sr.segment_code ELSE sr.result_status END) = :segment")
            params["segment"] = segment
        if category is not None:
            conditions.append("o.sme_category = :category")
            params["category"] = category
        if min_employees is not None:
            conditions.append("o.employee_count >= :minimum")
            params["minimum"] = min_employees
        if max_employees is not None:
            conditions.append("o.employee_count <= :maximum")
            params["maximum"] = max_employees
        if region_code == "Не указан":
            conditions.append("NULLIF(o.region_code, '') IS NULL")
        elif region_code is not None:
            conditions.append("o.region_code = :region")
            params["region"] = region_code
        if okved_class == "Не указан":
            conditions.append("NULLIF(o.okved_code, '') IS NULL")
        elif okved_class is not None:
            conditions.append("SUBSTR(o.okved_code, 1, 2) = :okved")
            params["okved"] = okved_class
        # SR contains a single result per observation/run under the project's data contract.
        source = """SELECT o.observation_id, e.inn, e.name, o.employee_count,
                  o.sme_category, o.region_code, o.okved_code,
                  CASE WHEN sr.result_status = 'ASSIGNED' THEN sr.segment_code
                       ELSE sr.result_status END AS segment
                  FROM employer_observation o
                  JOIN employer e ON e.employer_id = o.employer_id
                  JOIN segment_result sr ON sr.observation_id = o.observation_id
                  WHERE """ + " AND ".join(conditions)
        totals = session.execute(text("""SELECT
            COUNT(*) AS matched,
            COALESCE(SUM(CASE WHEN employee_count > 0 AND segment IN ('S1','S2','S3')
                THEN employee_count ELSE 0 END), 0) AS known_employees,
            COALESCE(SUM(CASE WHEN employee_count > 0 AND segment IN ('S1','S2','S3')
                THEN 1 ELSE 0 END), 0) AS with_positive_count,
            COALESCE(SUM(CASE WHEN segment = 'NO_EMPLOYEES' THEN 1 ELSE 0 END), 0) AS no_employees,
            COALESCE(SUM(CASE WHEN segment = 'MISSING_DATA' THEN 1 ELSE 0 END), 0) AS missing_data
            FROM (""" + source + ") candidates"), params).mappings().one()
        already = session.execute(text("""SELECT COUNT(*) FROM employer_selection_item i
            JOIN (""" + source + """) candidates ON candidates.observation_id = i.observation_id
            WHERE i.selection_id = :id"""), params).scalar_one()
        examples = session.execute(text("""SELECT inn, name, employee_count, sme_category,
            region_code, okved_code, segment FROM (""" + source + """) candidates
            ORDER BY inn LIMIT 10"""), params).mappings().all()
        added = 0
        if not preview:
            added = len(session.execute(text("""INSERT INTO employer_selection_item (selection_id, observation_id)
                SELECT :id, candidates.observation_id FROM (""" + source + """) candidates WHERE TRUE
                ON CONFLICT (selection_id, observation_id) DO NOTHING
                RETURNING observation_id"""), params).all())
        return {
            "selection_id": selection_id, "batch_id": selection["batch_id"],
            "run_id": selection["run_id"], "preview": preview,
            "matched": totals["matched"], "already_selected": already, "added": added,
            "known_employees": totals["known_employees"],
            "with_positive_count": totals["with_positive_count"],
            "no_employees": totals["no_employees"],
            "missing_data": totals["missing_data"],
            "examples": [dict(item) for item in examples],
        }
