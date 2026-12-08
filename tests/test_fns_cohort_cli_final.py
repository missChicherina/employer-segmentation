"""Selection of historical FNS snapshots is deterministic and source-bounded."""
from datetime import date
from scripts.build_fns_cohort import choose_archives


def test_choose_one_august_release_per_reporting_year():
    candidates=[(date(2024,7,10),'a','2024j'),(date(2024,8,10),'b','2024a'),
                (date(2024,9,10),'c','2024s'),(date(2025,8,10),'d','2025a')]
    assert choose_archives(candidates,[2023,2024])==[(date(2024,8,10),'2024a'),(date(2025,8,10),'2025a')]


def test_never_invents_missing_year():
    assert choose_archives([(date(2026,8,10),'x','x')],[2022])==[]
