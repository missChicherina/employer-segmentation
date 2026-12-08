"""Изолированные тесты построения профилей. БД не требуется."""
from services.profile_service import build_profiles


def make_item(segment, count, category="MICRO", region="52", okved="46"):
    return {
        "segment": segment,
        "employee_count": count,
        "sme_category": category,
        "region_code": region,
        "okved_class": okved,
    }


def test_all_five_segments_present():
    data = [make_item("S1", 1), make_item("S2", 16), make_item("S3", 51),
            make_item("NO_EMPLOYEES", 0), make_item("MISSING_DATA", None)]
    profiles = build_profiles(data)
    assert [p["segment"] for p in profiles] == [
        "S1", "S2", "S3", "NO_EMPLOYEES", "MISSING_DATA"]
    assert sum(p["count"] for p in profiles) == 5
    assert sum(p["share_percent"] for p in profiles) == 100


def test_positive_employee_statistics():
    data = [make_item("S1", 1), make_item("S1", 3), make_item("S1", 5)]
    result = build_profiles(data)[0]
    assert result["mean_positive_headcount"] == 3
    assert result["median_positive_headcount"] == 3
    assert (result["min_positive_headcount"], result["max_positive_headcount"]) == (1, 5)


def test_zero_and_missing_remain_distinct():
    profiles = build_profiles([make_item("NO_EMPLOYEES", 0),make_item("MISSING_DATA", None)])
    assert profiles[3]["known_headcount"] == 1
    assert profiles[4]["known_headcount"] == 0
    assert profiles[3]["mean_positive_headcount"] is None
    assert profiles[4]["mean_positive_headcount"] is None


def test_region_and_okved_completeness():
    profiles = build_profiles([make_item("S2", 20, region="", okved=""),make_item("S2", 30)])
    assert profiles[1]["known_region"] == 1
    assert profiles[1]["known_okved"] == 1
    assert profiles[1]["top_regions"][0] == {"code":"52","count":1} or profiles[1]["top_regions"][0] == {"code":"Не указан","count":1}


def test_empty_dataset():
    profiles = build_profiles([])
    assert len(profiles) == 5
    assert all(p["count"] == 0 and p["share_percent"] == 0 for p in profiles)
