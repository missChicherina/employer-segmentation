"""Regression checks for PostgreSQL nullable parameters and filter isolation."""
import pytest
from services import selection_service as service


@pytest.mark.parametrize("filters,required,forbidden", [
    ({"segment": "S1"}, ["= :segment"], [":region", ":okved", " IS NULL OR"]),
    ({"region_code": "52"}, ["o.region_code = :region"], [":segment", ":okved"]),
    ({"okved_class": "46"}, ["LEFT(o.okved_code, 2) = :okved"], [":region", ":segment"]),
    ({"segment": "S1", "region_code": "52", "okved_class": "46"},
     ["= :segment", "o.region_code = :region", "LEFT(o.okved_code, 2) = :okved"],
     [" IS NULL OR"]),
    ({"region_code": "Не указан"}, ["NULLIF(o.region_code, '') IS NULL"], [":region", ":okved"]),
    ({"okved_class": "Не указан"}, ["NULLIF(o.okved_code, '') IS NULL"], [":okved", ":region"]),
])
def test_where_conditions_are_typed_and_conjunctive(monkeypatch, filters, required, forbidden):
    queries = []

    class Result:
        def scalar_one(self):
            return 4

    class FakeSession:
        def __init__(self, *_): pass
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def begin(self): return self
        def execute(self, stmt, params):
            queries.append((str(stmt), params))
            return Result()

    monkeypatch.setattr(service, "Session", FakeSession)
    monkeypatch.setattr(service, "_selection", lambda *_: {"batch_id": 6, "run_id": 8})
    output = service.bulk_add_by_filters(1, preview=True, **filters)
    assert output["matched"] == 4
    assert output["added"] == 0
    assert len(queries) == 2
    for query, params in queries:
        assert "o.batch_id = :batch AND sr.run_id = :run" in query
        for phrase in required:
            assert phrase in query, query
        for phrase in forbidden:
            assert phrase not in query, query
    assert " OR " not in queries[0][0]


def test_missing_selection_is_handled(monkeypatch):
    class FakeSession:
        def __init__(self, *_): pass
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def begin(self): return self
    monkeypatch.setattr(service, "Session", FakeSession)
    def missing(*_):
        raise LookupError("Подборка не найдена.")
    monkeypatch.setattr(service, "_selection", missing)
    with pytest.raises(LookupError, match="Подборка не найдена"):
        service.bulk_add_by_filters(100, segment="S1", preview=True)
