"""Постоянные рабочие подборки, привязанные к срезу и расчету RULES."""
import csv
from io import StringIO

from sqlalchemy import text
from sqlalchemy.orm import Session
from database import engine

SCENARIOS = {"ANALYTICS", "B2B", "PAYROLL"}


def _selection(session, selection_id):
    item = session.execute(text("""
        SELECT selection_id, batch_id, run_id, scenario, title, created_at
        FROM employer_selection WHERE selection_id = :id
    """), {"id": selection_id}).mappings().one_or_none()
    if item is None:
        raise LookupError("Подборка не найдена.")
    return dict(item)


def create_selection(batch_id, run_id, scenario, title):
    title = title.strip()
    if scenario not in SCENARIOS:
        raise ValueError("Неизвестный сценарий подборки.")
    if not 1 <= len(title) <= 150:
        raise ValueError("Название должно содержать от 1 до 150 символов.")

    with Session(engine) as session, session.begin():
        run = session.execute(text("""
            SELECT r.run_id FROM analysis_run r
            JOIN import_batch b ON b.batch_id = r.batch_id
            WHERE r.run_id = :run AND r.batch_id = :batch
              AND r.method = 'RULES' AND r.status = 'COMPLETED'
              AND b.status = 'COMPLETED'
        """), {"run": run_id, "batch": batch_id}).first()
        if run is None:
            raise ValueError("Нужен завершенный расчет RULES выбранной загрузки.")
        row = session.execute(text("""
            INSERT INTO employer_selection (batch_id, run_id, scenario, title)
            VALUES (:batch, :run, :scenario, :title)
            RETURNING selection_id
        """), {"batch": batch_id, "run": run_id,
               "scenario": scenario, "title": title}).one()
        return {"selection_id": row.selection_id, "batch_id": batch_id,
                "run_id": run_id, "scenario": scenario, "title": title, "count": 0}


def list_selections():
    with Session(engine) as session:
        rows = session.execute(text("""
            SELECT s.selection_id, s.batch_id, s.run_id, s.scenario,
                   s.title, s.created_at, COUNT(i.observation_id) AS count
            FROM employer_selection s
            LEFT JOIN employer_selection_item i ON i.selection_id = s.selection_id
            GROUP BY s.selection_id, s.batch_id, s.run_id, s.scenario, s.title, s.created_at
            ORDER BY s.selection_id DESC
        """)).mappings().all()
        return [dict(row) for row in rows]


def get_selection(selection_id):
    with Session(engine) as session:
        selection = _selection(session, selection_id)
        rows = session.execute(text("""
            SELECT e.inn, e.name, o.employee_count, o.employee_year,
                   o.sme_category, o.region_code, o.okved_code,
                   CASE WHEN sr.result_status = 'ASSIGNED'
                        THEN sr.segment_code ELSE sr.result_status END AS segment
            FROM employer_selection_item i
            JOIN employer_selection s ON s.selection_id = i.selection_id
            JOIN employer_observation o ON o.observation_id = i.observation_id
            JOIN employer e ON e.employer_id = o.employer_id
            LEFT JOIN segment_result sr ON sr.observation_id = o.observation_id
                                       AND sr.run_id = s.run_id
            WHERE i.selection_id = :id AND o.batch_id = s.batch_id
            ORDER BY e.inn
        """), {"id": selection_id}).mappings().all()
        selection["count"] = len(rows)
        selection["employers"] = [dict(row) for row in rows]
        return selection


def add_employer(selection_id, inn):
    with Session(engine) as session, session.begin():
        selection = _selection(session, selection_id)
        row = session.execute(text("""
            SELECT o.observation_id
            FROM employer_observation o
            JOIN employer e ON e.employer_id = o.employer_id
            WHERE o.batch_id = :batch AND e.inn = :inn
        """), {"batch": selection["batch_id"], "inn": inn}).one_or_none()
        if row is None:
            raise LookupError("Работодатель не найден в срезе этой подборки.")
        inserted = session.execute(text("""
            INSERT INTO employer_selection_item (selection_id, observation_id)
            VALUES (:id, :observation)
            ON CONFLICT (selection_id, observation_id) DO NOTHING
            RETURNING observation_id
        """), {"id": selection_id, "observation": row.observation_id}).first()
        return {"selection_id": selection_id, "inn": inn, "added": inserted is not None}


def remove_employer(selection_id, inn):
    with Session(engine) as session, session.begin():
        selection = _selection(session, selection_id)
        result = session.execute(text("""
            DELETE FROM employer_selection_item i
            USING employer_observation o, employer e
            WHERE i.selection_id = :id
              AND i.observation_id = o.observation_id
              AND o.employer_id = e.employer_id
              AND o.batch_id = :batch
              AND e.inn = :inn
        """), {"id": selection_id, "batch": selection["batch_id"], "inn": inn})
        if result.rowcount == 0:
            raise LookupError("Работодатель отсутствует в подборке.")
        return {"removed": True}


def _csv_safe(value):
    if value is None:
        return ""
    value = str(value)
    if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")):
        value = "'" + value
    return value


def selection_csv(selection_id):
    data = get_selection(selection_id)
    out = StringIO(newline="")
    writer = csv.writer(out, delimiter=";", lineterminator="\r\n")
    fields = [
        ("ИНН", "inn"), ("Название", "name"),
        ("Численность", "employee_count"), ("Год численности", "employee_year"),
        ("Сегмент", "segment"), ("Категория МСП", "sme_category"),
        ("Регион", "region_code"), ("ОКВЭД", "okved_code"),
    ]
    writer.writerow([heading for heading, _ in fields])
    for row in data["employers"]:
        writer.writerow([_csv_safe(row.get(key)) for _, key in fields])
    return "\ufeff" + out.getvalue()


VALID_SEGMENTS = {"S1", "S2", "S3", "NO_EMPLOYEES", "MISSING_DATA"}


def bulk_add_by_filters(selection_id, *, segment=None, region_code=None,
                        okved_class=None, preview=False):
    """Preview or insert saved RULES results from the selection's batch/run.

    A blank value is ignored; 'Не указан' means NULL/empty for region/OKVED.
    Execution is atomic and duplicate-free. SQL values are always bound.
    """
    values = (segment, region_code, okved_class)
    if not any(value is not None for value in values):
        raise ValueError("Укажите хотя бы один фильтр для массового добавления.")
    if segment is not None and segment not in VALID_SEGMENTS:
        raise ValueError("Некорректный сегмент.")
    if region_code is not None and region_code != "Не указан" and (
        len(region_code) != 2 or not region_code.isascii() or not region_code.isdigit()
    ):
        raise ValueError("Код региона должен содержать две цифры.")
    if okved_class is not None and okved_class != "Не указан" and (
        len(okved_class) != 2 or not okved_class.isascii() or not okved_class.isdigit()
    ):
        raise ValueError("Класс ОКВЭД должен содержать две цифры.")

    with Session(engine) as session, session.begin():
        selection = _selection(session, selection_id)
        params = {
            "selection": selection_id, "batch": selection["batch_id"],
            "run": selection["run_id"], "segment": segment,
            "region": region_code, "okved": okved_class,
        }
        # Optional predicates are assembled only for supplied filters.
        # PostgreSQL cannot infer the type of an untyped NULL in ":region IS NULL".
        # Keeping each predicate inside an AND also prevents OR precedence leaks.
        conditions = ["o.batch_id = :batch", "sr.run_id = :run"]
        if segment is not None:
            conditions.append("""(
                CASE WHEN sr.result_status = 'ASSIGNED'
                     THEN sr.segment_code ELSE sr.result_status END
            ) = :segment""")
        if region_code == "Не указан":
            conditions.append("NULLIF(o.region_code, '') IS NULL")
        elif region_code is not None:
            conditions.append("o.region_code = :region")
        if okved_class == "Не указан":
            conditions.append("NULLIF(o.okved_code, '') IS NULL")
        elif okved_class is not None:
            conditions.append("LEFT(o.okved_code, 2) = :okved")

        candidates = """
            SELECT o.observation_id
            FROM employer_observation o
            JOIN segment_result sr ON sr.observation_id = o.observation_id
            WHERE """ + " AND ".join(conditions)
        matched = session.execute(
            text("SELECT COUNT(*) FROM (" + candidates + ") candidates"), params
        ).scalar_one()
        already = session.execute(text("""
            SELECT COUNT(*) FROM employer_selection_item i
            JOIN (""" + candidates + """) candidates
              ON candidates.observation_id = i.observation_id
            WHERE i.selection_id = :selection
        """), params).scalar_one()

        inserted = 0
        if not preview:
            inserted = len(session.execute(text("""
                INSERT INTO employer_selection_item (selection_id, observation_id)
                SELECT :selection, candidates.observation_id
                FROM (""" + candidates + """) candidates
                ON CONFLICT (selection_id, observation_id) DO NOTHING
                RETURNING observation_id
            """), params).all())
        return {
            "selection_id": selection_id, "run_id": selection["run_id"],
            "batch_id": selection["batch_id"], "matched": matched,
            "already_selected": already, "added": inserted,
            "preview": preview,
        }
