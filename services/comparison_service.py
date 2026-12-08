"""Сравнение двух постоянных подборок одного расчета без изменения БД.

Метрики относятся к наблюдениям в конкретном срезе, а не к успешности продаж.
"""
from sqlalchemy import text
from sqlalchemy.orm import Session

from database import engine
from services.selection_service import _selection

SEGMENTS = ("S1", "S2", "S3", "NO_EMPLOYEES", "MISSING_DATA")


def _metrics(session, selection):
    values = session.execute(text("""
        SELECT
            COUNT(*) AS total,
            COALESCE(SUM(CASE WHEN sr.result_status = 'ASSIGNED'
                                 AND o.employee_count > 0
                              THEN o.employee_count ELSE 0 END), 0) AS known_employees,
            COALESCE(SUM(CASE WHEN sr.result_status = 'ASSIGNED'
                                 AND o.employee_count > 0
                              THEN 1 ELSE 0 END), 0) AS with_positive_count,
            COALESCE(SUM(CASE WHEN NULLIF(o.region_code, '') IS NOT NULL
                              THEN 1 ELSE 0 END), 0) AS with_region,
            COALESCE(SUM(CASE WHEN NULLIF(o.okved_code, '') IS NOT NULL
                              THEN 1 ELSE 0 END), 0) AS with_okved,
            COALESCE(SUM(CASE WHEN sr.result_status = 'NO_EMPLOYEES'
                              THEN 1 ELSE 0 END), 0) AS no_employees,
            COALESCE(SUM(CASE WHEN sr.result_status = 'MISSING_DATA'
                              THEN 1 ELSE 0 END), 0) AS missing_data
        FROM employer_selection_item i
        JOIN employer_observation o ON o.observation_id = i.observation_id
        JOIN segment_result sr ON sr.observation_id = o.observation_id
                              AND sr.run_id = :run
        WHERE i.selection_id = :selection AND o.batch_id = :batch
    """), {"selection": selection["selection_id"], "run": selection["run_id"], "batch": selection["batch_id"]}).mappings().one()
    distributions = session.execute(text("""
        SELECT CASE WHEN sr.result_status = 'ASSIGNED' THEN sr.segment_code
                    ELSE sr.result_status END AS code, COUNT(*) AS quantity
        FROM employer_selection_item i
        JOIN employer_observation o ON o.observation_id = i.observation_id
        JOIN segment_result sr ON sr.observation_id = o.observation_id
                              AND sr.run_id = :run
        WHERE i.selection_id = :selection AND o.batch_id = :batch
        GROUP BY code
    """), {"selection": selection["selection_id"], "run": selection["run_id"], "batch": selection["batch_id"]}).mappings().all()
    by_segment = {segment: 0 for segment in SEGMENTS}
    for item in distributions:
        if item["code"] not in by_segment:
            raise ValueError("В расчете найден неизвестный код сегмента.")
        by_segment[item["code"]] = int(item["quantity"])
    result = dict(selection)
    result["total"] = int(values["total"])
    result["known_employees"] = int(values["known_employees"])
    result["with_positive_count"] = int(values["with_positive_count"])
    result["with_region"] = int(values["with_region"])
    result["with_okved"] = int(values["with_okved"])
    result["no_employees"] = int(values["no_employees"])
    result["missing_data"] = int(values["missing_data"])
    result["average_positive"] = (round(result["known_employees"] / result["with_positive_count"], 2)
                                  if result["with_positive_count"] else None)
    result["segments"] = by_segment
    if sum(by_segment.values()) != result["total"]:
        raise ValueError("Часть организаций подборки не имеет результата выбранного расчета.")
    return result


def compare_selections(first_id: int, second_id: int):
    if first_id == second_id:
        raise ValueError("Выберите две разные подборки.")
    with Session(engine) as session:
        first = _selection(session, first_id)
        second = _selection(session, second_id)
        if (first["batch_id"], first["run_id"]) != (second["batch_id"], second["run_id"]):
            raise ValueError("Сравнивать можно подборки одной загрузки и одного расчета.")
        first_result = _metrics(session, first)
        second_result = _metrics(session, second)
        common = session.execute(text("""
            SELECT COUNT(*)
            FROM employer_selection_item a
            JOIN employer_selection_item b ON b.observation_id = a.observation_id
            WHERE a.selection_id = :first AND b.selection_id = :second
        """), {"first": first_id, "second": second_id}).scalar_one()
        common = int(common)
        union_count = first_result["total"] + second_result["total"] - common
        return {
            "batch_id": first["batch_id"], "run_id": first["run_id"],
            "first": first_result, "second": second_result,
            "intersection": common, "union": union_count,
            "jaccard_percent": round(common / union_count * 100, 2) if union_count else None,
            "note": "Сходство описывает пересечение двух списков. Оно не измеряет качество сегментации или вероятность сделки.",
        }
