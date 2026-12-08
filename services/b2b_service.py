"""B2B-подбор целевой группы по наблюдаемым признакам ФНС."""
from sqlalchemy import text
from sqlalchemy.orm import Session
from database import engine

from services.selection_service import _selection

SEGMENTS = {"S1", "S2", "S3", "NO_EMPLOYEES", "MISSING_DATA"}
CATEGORIES = {"MICRO", "SMALL", "MEDIUM"}


def _validate(segment, category, min_employees, max_employees, region_code, okved_class):
    if not any(value is not None for value in (
        segment, category, min_employees, max_employees, region_code, okved_class
    )):
        raise ValueError("Укажите хотя бы один критерий отбора.")
    if segment is not None and segment not in SEGMENTS:
        raise ValueError("Неизвестный сегмент.")
    if category is not None and category not in CATEGORIES:
        raise ValueError("Неизвестная категория МСП.")
    if min_employees is not None and min_employees < 1:
        raise ValueError("Минимальная численность должна быть не меньше единицы.")
    if max_employees is not None and max_employees < 1:
        raise ValueError("Максимальная численность должна быть не меньше единицы.")
    if min_employees is not None and max_employees is not None and min_employees > max_employees:
        raise ValueError("Минимальная численность превышает максимальную.")
    for name, value in (("региона", region_code), ("ОКВЭД", okved_class)):
        if value is not None and value != "Не указан" and (
            len(value) != 2 or not value.isascii() or not value.isdecimal()
        ):
            raise ValueError(f"Код {name} должен содержать две цифры.")


def target_employers(selection_id, *, segment=None, category=None,
                     min_employees=None, max_employees=None, region_code=None,
                     okved_class=None, preview=True):
    """Проверить либо атомарно сохранить результаты в B2B-подборке.

    Каждый запрос ограничен batch_id и run_id самой подборки.
    SQL формируется только из указанных фильтров, чтобы избежать
    неоднозначных NULL-параметров PostgreSQL.
    """
    _validate(segment, category, min_employees, max_employees, region_code, okved_class)
    with Session(engine) as session, session.begin():
        selection = _selection(session, selection_id)
        if selection["scenario"] != "B2B":
            raise ValueError("Для целевого отбора нужна подборка сценария B2B.")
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

        source = """SELECT o.observation_id, e.inn, e.name, o.employee_count,
                  o.sme_category, o.region_code, o.okved_code,
                  CASE WHEN sr.result_status = 'ASSIGNED' THEN sr.segment_code
                       ELSE sr.result_status END AS segment
                  FROM employer_observation o
                  JOIN employer e ON e.employer_id = o.employer_id
                  JOIN segment_result sr ON sr.observation_id = o.observation_id
                  WHERE """ + " AND ".join(conditions)
        matched = session.execute(text(
            "SELECT COUNT(*) FROM (" + source + ") candidates"
        ), params).scalar_one()
        already = session.execute(text("""
            SELECT COUNT(*) FROM employer_selection_item i
            JOIN (""" + source + """) candidates ON candidates.observation_id = i.observation_id
            WHERE i.selection_id = :id
        """), params).scalar_one()
        examples = session.execute(text("""
            SELECT inn, name, employee_count, sme_category, region_code,
                   okved_code, segment FROM (""" + source + """) candidates
            ORDER BY inn LIMIT 10
        """), params).mappings().all()
        added = 0
        if not preview:
            added = len(session.execute(text("""
                INSERT INTO employer_selection_item (selection_id, observation_id)
                SELECT :id, candidates.observation_id FROM (""" + source + """) candidates WHERE TRUE
                ON CONFLICT (selection_id, observation_id) DO NOTHING
                RETURNING observation_id
            """), params).all())
        return {"selection_id": selection_id, "batch_id": selection["batch_id"],
                "run_id": selection["run_id"], "matched": matched,
                "already_selected": already, "added": added,
                "preview": preview, "examples": [dict(row) for row in examples]}
