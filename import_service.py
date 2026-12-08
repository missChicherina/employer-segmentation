
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from io import BytesIO

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from database import engine
from models import Employer, EmployerObservation, ImportBatch


REQUIRED_COLUMNS = {
    "inn",
    "name",
    "sme_category",
    "employee_count",
    "employee_year",
}

OPTIONAL_COLUMNS = {
    "ogrn",
    "okved_code",
    "region_code",
    "registration_date",
    "annual_income",
    "income_year",
}

ALLOWED_CATEGORIES = {"MICRO", "SMALL", "MEDIUM"}
MAX_ROWS = 5000


def clean(value):
    """Преобразует ячейку в строку без лишних пробелов."""
    if value is None:
        return ""
    return str(value).strip()


def parse_integer(value, field, maximum=None):
    """Проверяет целое неотрицательное число."""
    value = clean(value)

    if not value:
        return None

    if not value.isascii() or not value.isdecimal():
        raise ValueError(f"{field}: требуется целое число.")

    number = int(value)

    if maximum is not None and number > maximum:
        raise ValueError(f"{field}: слишком большое значение.")

    return number


def parse_date(value, field):
    """Читает дату в формате ГГГГ-ММ-ДД."""
    value = clean(value)

    if not value:
        return None

    try:
        return date.fromisoformat(value)
    except ValueError:
        try:
            return datetime.fromisoformat(value).date()
        except ValueError:
            raise ValueError(
                f"{field}: требуется дата ГГГГ-ММ-ДД."
            )


def parse_income(value):
    """Проверяет годовой доход."""
    value = clean(value)

    if not value:
        return None

    try:
        result = Decimal(value)
    except InvalidOperation:
        raise ValueError("annual_income: неверное число.")

    if not result.is_finite() or result < 0:
        raise ValueError("annual_income: неверное значение.")

    if result > Decimal("9999999999999999.99"):
        raise ValueError("annual_income: значение слишком велико.")

    if result.as_tuple().exponent < -2:
        raise ValueError(
            "annual_income: допускается не более 2 знаков "
            "после десятичной точки."
        )

    return result


def valid_inn(inn):
    """Проверяет формат и контрольную цифру ИНН юрлица."""
    if len(inn) != 10 or not inn.isascii() or not inn.isdigit():
        return False

    weights = [2, 4, 10, 3, 5, 9, 4, 6, 8]

    checksum = sum(
        int(digit) * weight
        for digit, weight in zip(inn[:9], weights)
    ) % 11 % 10

    return checksum == int(inn[9])


def validate_row(raw, snapshot_date):
    """Проверяет одну организацию из файла."""
    row = {key: clean(value) for key, value in raw.items()}

    inn = row["inn"]
    name = row["name"]
    category = row["sme_category"].upper()

    if not valid_inn(inn):
        raise ValueError("Некорректный ИНН юридического лица.")

    if not name or len(name) > 500:
        raise ValueError("name: название отсутствует или слишком длинное.")

    if category not in ALLOWED_CATEGORIES:
        raise ValueError(
            "sme_category: требуется MICRO, SMALL или MEDIUM."
        )

    ogrn = row.get("ogrn", "")
    if ogrn and (
        len(ogrn) != 13 or not ogrn.isascii() or not ogrn.isdigit()
    ):
        raise ValueError("ogrn: требуется 13 цифр.")

    for field, limit in [
        ("okved_code", 20),
        ("region_code", 10),
    ]:
        if len(row.get(field, "")) > limit:
            raise ValueError(f"{field}: значение слишком длинное.")

    employee_count = parse_integer(
        row["employee_count"], "employee_count", 2_000_000_000
    )
    employee_year = parse_integer(
        row["employee_year"], "employee_year", snapshot_date.year
    )

    if (employee_count is None) != (employee_year is None):
        raise ValueError(
            "Численность и год численности должны "
            "быть указаны вместе."
        )

    if employee_year is not None and employee_year < 1900:
        raise ValueError("employee_year: неверный год.")

    registration_date = parse_date(
        row.get("registration_date", ""), "registration_date"
    )

    if registration_date and registration_date > snapshot_date:
        raise ValueError(
            "Дата регистрации позднее даты среза."
        )

    income = parse_income(row.get("annual_income", ""))
    income_year = parse_integer(
        row.get("income_year", ""), "income_year",
        snapshot_date.year
    )

    if (income is None) != (income_year is None):
        raise ValueError(
            "Доход и год дохода должны быть указаны вместе."
        )

    if income_year is not None and income_year < 1900:
        raise ValueError("income_year: неверный год.")

    return {
        "inn": inn,
        "name": name,
        "ogrn": ogrn or None,
        "sme_category": category,
        "employee_count": employee_count,
        "employee_year": employee_year,
        "okved_code": row.get("okved_code") or None,
        "region_code": row.get("region_code") or None,
        "registration_date": registration_date,
        "annual_income": income,
        "income_year": income_year,
    }


def read_employers_file(content, filename, snapshot_date):
    """Читает CSV/XLSX и проверяет все строки."""

    extension = filename.lower().rsplit(".", 1)[-1]

    try:
        if extension == "csv":
            frame = pd.read_csv(
                BytesIO(content),
                encoding="utf-8-sig",
                sep=",",
                dtype=str,
                keep_default_na=False,
            )
        elif extension == "xlsx":
            frame = pd.read_excel(
                BytesIO(content),
                sheet_name=0,
                engine="openpyxl",
                dtype=str,
                keep_default_na=False,
            )
        else:
            raise ValueError("Разрешены только файлы CSV и XLSX.")
    except ValueError as error:
        if "Разрешены только" in str(error):
            raise
        raise ValueError(
            "Не удалось прочитать файл. Проверь формат и содержимое."
        ) from error
    except Exception as error:
        raise ValueError(
            "Не удалось прочитать файл. Проверь формат и содержимое."
        ) from error

    if frame.empty:
        raise ValueError("Файл не содержит организаций.")

    if len(frame) > MAX_ROWS:
        raise ValueError(
            f"В одной загрузке допускается не более {MAX_ROWS} строк."
        )

    columns = [str(column).strip().lower() for column in frame.columns]

    if len(columns) != len(set(columns)):
        raise ValueError("Названия столбцов повторяются.")

    frame.columns = columns

    missing = REQUIRED_COLUMNS - set(columns)
    unknown = set(columns) - REQUIRED_COLUMNS - OPTIONAL_COLUMNS

    if missing:
        raise ValueError(
            "Не хватает столбцов: " + ", ".join(sorted(missing))
        )

    if unknown:
        raise ValueError(
            "Неизвестные столбцы: " + ", ".join(sorted(unknown))
        )

    records = []
    seen_inn = set()

    for number, raw in enumerate(
        frame.to_dict(orient="records"), start=2
    ):
        try:
            record = validate_row(raw, snapshot_date)

            if record["inn"] in seen_inn:
                raise ValueError("Повторный ИНН внутри файла.")

            seen_inn.add(record["inn"])
            records.append(record)

        except ValueError as error:
            raise ValueError(
                f"Строка {number}: {error}"
            ) from error

    return records


def save_import(records, filename, snapshot_date):
    """Сохраняет загрузку и наблюдения одной транзакцией."""

    created = 0
    reused = 0

    with Session(engine) as session:
        with session.begin():

            batch = ImportBatch(
                source_name=filename,
                snapshot_date=snapshot_date,
                status="COMPLETED",
            )
            session.add(batch)
            session.flush()

            for item in records:
                employer = session.scalar(
                    select(Employer).where(
                        Employer.inn == item["inn"]
                    )
                )

                if employer is None:
                    employer = Employer(
                        inn=item["inn"],
                        name=item["name"],
                        ogrn=item["ogrn"],
                    )
                    session.add(employer)
                    session.flush()
                    created += 1
                else:
                    reused += 1

                observation = EmployerObservation(
                    employer_id=employer.employer_id,
                    batch_id=batch.batch_id,
                    sme_category=item["sme_category"],
                    employee_count=item["employee_count"],
                    employee_year=item["employee_year"],
                    okved_code=item["okved_code"],
                    region_code=item["region_code"],
                    registration_date=item["registration_date"],
                    annual_income=item["annual_income"],
                    income_year=item["income_year"],
                )
                session.add(observation)

            session.flush()
            batch_id = batch.batch_id

    return {
        "status": "COMPLETED",
        "batch_id": batch_id,
        "snapshot_date": snapshot_date.isoformat(),
        "observations_created": len(records),
        "employers_created": created,
        "employers_reused": reused,
    }
