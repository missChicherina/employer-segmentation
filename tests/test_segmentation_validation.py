"""Модульные испытания функций импорта и сегментации без записи в БД."""
from datetime import date
from io import BytesIO

import pytest

from import_service import (
    parse_integer, parse_income, read_employers_file, validate_row, valid_inn,
)
from segmentation import classify_employer, validate_rules


SNAPSHOT = date(2026, 11, 10)
RULES = {
    "feature": "employee_count",
    "segments": [
        {"code": "S1", "min": 1, "max": 15},
        {"code": "S2", "min": 16, "max": 50},
        {"code": "S3", "min": 51, "max": None},
    ],
}


def valid_row(**updates):
    row = {
        "inn": "0229951687", "name": "Тестовая организация",
        "sme_category": "MICRO", "employee_count": "15",
        "employee_year": "2025", "ogrn": "",
        "okved_code": "62.01", "region_code": "02",
        "registration_date": "", "annual_income": "", "income_year": "",
    }
    row.update(updates)
    return row


@pytest.fixture
def segments():
    return validate_rules(RULES)


@pytest.mark.parametrize(
    "count, code, status",
    [
        (None, None, "MISSING_DATA"),
        (0, None, "NO_EMPLOYEES"),
        (1, "S1", "ASSIGNED"),
        (15, "S1", "ASSIGNED"),
        (16, "S2", "ASSIGNED"),
        (50, "S2", "ASSIGNED"),
        (51, "S3", "ASSIGNED"),
        (250, "S3", "ASSIGNED"),
    ],
)
def test_classification_boundaries(segments, count, code, status):
    actual_code, actual_status, explanation = classify_employer(count, segments)
    assert (actual_code, actual_status) == (code, status)
    assert explanation
    if count is not None and count > 0:
        assert f"{count} чел." in explanation


def test_negative_classification_rejected(segments):
    with pytest.raises(ValueError):
        classify_employer(-1, segments)


@pytest.mark.parametrize(
    "bad_rules",
    [
        {"feature": "annual_income", "segments": RULES["segments"]},
        {"feature": "employee_count", "segments": []},
        {"feature": "employee_count", "segments": [
            {"code": "S1", "min": 2, "max": 15}]},
        {"feature": "employee_count", "segments": [
            {"code": "S1", "min": 1, "max": 15},
            {"code": "S2", "min": 17, "max": None}]},
        {"feature": "employee_count", "segments": [
            {"code": "S1", "min": 1, "max": 15},
            {"code": "S1", "min": 16, "max": None}]},
        {"feature": "employee_count", "segments": [
            {"code": "S1", "min": 1, "max": None},
            {"code": "S2", "min": 16, "max": 50}]},
    ],
)
def test_invalid_rule_sets_rejected(bad_rules):
    with pytest.raises(ValueError):
        validate_rules(bad_rules)


@pytest.mark.parametrize("count", ["", "0", "1", "15", "16", "50", "51", "250"])
def test_import_count_is_preserved(count):
    year = "" if count == "" else "2025"
    record = validate_row(valid_row(employee_count=count, employee_year=year), SNAPSHOT)
    assert record["employee_count"] == (None if count == "" else int(count))
    assert record["employee_year"] == (None if count == "" else 2025)


@pytest.mark.parametrize("value", ["-1", "1.5", "abc", "2000000001"])
def test_import_rejects_invalid_headcount(value):
    with pytest.raises(ValueError):
        validate_row(valid_row(employee_count=value), SNAPSHOT)


def test_import_rejects_count_without_year():
    with pytest.raises(ValueError, match="вместе"):
        validate_row(valid_row(employee_year=""), SNAPSHOT)


def test_import_rejects_year_without_count():
    with pytest.raises(ValueError, match="вместе"):
        validate_row(valid_row(employee_count=""), SNAPSHOT)


@pytest.mark.parametrize("inn, expected", [
    ("0229951687", True), ("0229951688", False), ("229951687", False),
])
def test_inn_validation(inn, expected):
    assert valid_inn(inn) is expected


def test_import_preserves_leading_zero_inn():
    assert validate_row(valid_row(), SNAPSHOT)["inn"] == "0229951687"


def test_import_rejects_unknown_category():
    with pytest.raises(ValueError, match="sme_category"):
        validate_row(valid_row(sme_category="UNKNOWN"), SNAPSHOT)


def test_import_rejects_future_registration_date():
    with pytest.raises(ValueError, match="регистрации"):
        validate_row(valid_row(registration_date="2026-11-11"), SNAPSHOT)


def test_income_rejects_negative_and_nan():
    for value in ["-0.01", "NaN", "Infinity", "1.234"]:
        with pytest.raises(ValueError):
            parse_income(value)


def make_csv(*rows):
    fields = ["inn", "name", "sme_category", "employee_count", "employee_year"]
    lines = [",".join(fields)]
    for row in rows:
        lines.append(",".join(str(row[key]) for key in fields))
    return ("\ufeff" + "\n".join(lines) + "\n").encode("utf-8")


def test_csv_reading_with_bom_and_leading_zero():
    records = read_employers_file(make_csv(valid_row()), "sample.csv", SNAPSHOT)
    assert len(records) == 1
    assert records[0]["inn"] == "0229951687"
    assert records[0]["employee_count"] == 15


def test_csv_rejects_duplicate_inn():
    content = make_csv(valid_row(), valid_row(name="Дубликат"))
    with pytest.raises(ValueError, match="Повторный ИНН"):
        read_employers_file(content, "duplicate.csv", SNAPSHOT)


def test_csv_rejects_missing_column():
    with pytest.raises(ValueError, match="Не хватает столбцов"):
        read_employers_file(b"inn,name\n0229951687,Test\n", "bad.csv", SNAPSHOT)


def test_csv_rejects_unsupported_extension():
    with pytest.raises(ValueError, match="Разрешены только"):
        read_employers_file(b"anything", "bad.txt", SNAPSHOT)


def test_csv_rejects_empty_file():
    with pytest.raises(ValueError):
        read_employers_file(b"", "empty.csv", SNAPSHOT)
