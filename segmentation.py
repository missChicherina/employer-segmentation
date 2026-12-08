
from collections import Counter
from datetime import date, datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from database import engine
from models import (
    AnalysisRun,
    EmployerObservation,
    ImportBatch,
    SegmentResult,
    SegmentationRuleSet,
)


def validate_rules(rules):
    """Проверяет корректность интервалов сегментации."""

    if rules.get("feature") != "employee_count":
        raise ValueError("Неподдерживаемый признак сегментации.")

    segments = rules.get("segments")

    if not isinstance(segments, list) or not segments:
        raise ValueError("Список сегментов пуст.")

    expected_min = 1
    codes = set()

    for index, segment in enumerate(segments):
        code = segment.get("code")
        lower = segment.get("min")
        upper = segment.get("max")

        if not isinstance(code, str) or not code:
            raise ValueError("У сегмента отсутствует код.")

        if code in codes:
            raise ValueError("Коды сегментов повторяются.")

        codes.add(code)

        if type(lower) is not int or lower != expected_min:
            raise ValueError(
                "Интервалы должны начинаться с 1 "
                "и идти без пропусков."
            )

        if upper is None:
            if index != len(segments) - 1:
                raise ValueError(
                    "Открытый интервал должен быть последним."
                )
        else:
            if type(upper) is not int or upper < lower:
                raise ValueError("Некорректная верхняя граница.")

            expected_min = upper + 1

    return segments


def classify_employer(employee_count, segments):
    """Определяет сегмент и формирует объяснение."""

    if employee_count is None:
        return (
            None,
            "MISSING_DATA",
            "Численность работников отсутствует.",
        )

    if employee_count == 0:
        return (
            None,
            "NO_EMPLOYEES",
            "Указана нулевая численность работников.",
        )

    for segment in segments:
        lower = segment["min"]
        upper = segment["max"]

        if employee_count >= lower and (
            upper is None or employee_count <= upper
        ):
            if upper is None:
                interval = f"от {lower} работников"
            else:
                interval = f"от {lower} до {upper} работников"

            return (
                segment["code"],
                "ASSIGNED",
                (
                    f"Численность {employee_count} чел. "
                    f"входит в интервал {interval}."
                ),
            )

    raise ValueError(
        f"Не удалось определить сегмент для {employee_count}."
    )


def run_segmentation_by_batch_id(batch_id: int):
    """Сегментация организаций выбранной загрузки."""

    if batch_id < 1:
        raise ValueError("Номер загрузки должен быть положительным.")

    with Session(engine) as session:
        with session.begin():

            # 1. Находим загрузку по ее уникальному номеру
            batch = session.get(ImportBatch, batch_id)

            if batch is None:
                raise LookupError(
                    f"Загрузка с номером {batch_id} не найдена."
                )

            if batch.status != "COMPLETED":
                raise ValueError(
                    "Сегментация доступна только для "
                    "успешно завершенной загрузки."
                )

            # 2. Находим действующую для расчета версию правил
            rule_set = session.scalar(
                select(SegmentationRuleSet).where(
                    SegmentationRuleSet.name == "EMPLOYEE_COUNT",
                    SegmentationRuleSet.version == 1,
                )
            )

            if rule_set is None:
                raise ValueError("Набор правил версии 1 не найден.")

            segments = validate_rules(rule_set.rules_json)

            # 3. Получаем наблюдения выбранной загрузки
            observations = session.scalars(
                select(EmployerObservation)
                .where(
                    EmployerObservation.batch_id == batch_id
                )
                .order_by(
                    EmployerObservation.observation_id
                )
            ).all()

            if not observations:
                raise ValueError(
                    "В выбранной загрузке нет работодателей."
                )

            # 4. Создаем запись о новом расчете
            run = AnalysisRun(
                batch_id=batch_id,
                rule_set_id=rule_set.rule_set_id,
                method="RULES",
                parameters_json={
                    "feature": "employee_count",
                    "rule_version": rule_set.version,
                },
                status="RUNNING",
            )

            session.add(run)
            session.flush()

            counts = Counter()

            # 5. Распределяем работодателей по сегментам
            for observation in observations:
                code, status, explanation = classify_employer(
                    observation.employee_count,
                    segments,
                )

                result = SegmentResult(
                    run_id=run.run_id,
                    observation_id=observation.observation_id,
                    segment_code=code,
                    result_status=status,
                    explanation=explanation,
                )

                session.add(result)

                category = (
                    code if code is not None else status
                )
                counts[category] += 1

            session.flush()

            # 6. Завершаем расчет
            run.status = "COMPLETED"
            run.completed_at = datetime.now(timezone.utc)

            result_data = {
                "run_id": run.run_id,
                "batch_id": batch_id,
                "snapshot_date": batch.snapshot_date.isoformat(),
                "method": "RULES",
                "status": "COMPLETED",
                "total": len(observations),
                "counts": dict(counts),
            }

        # Здесь транзакция уже успешно завершена
        return result_data
