"""Pure tests for the supplementary 2024 FNS cohort selection."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
import sys

# Run from the project root: python -m unittest tests.test_fns_anchor_stratified
from scripts.build_fns_anchor_stratified import (
    ingest_records, selected_counts, fulfilled, valid_inn, segment_count,
    read_exclusions, write_outputs,
)


class StratifiedCohortTests(unittest.TestCase):
    def test_segmentation_boundaries(self):
        values = {0: None, -1: None, 1: "S1", 15: "S1", 16: "S2",
                  50: "S2", 51: "S3", 100: "S3", "": None}
        for n, segment in values.items():
            self.assertEqual(segment_count(n), segment)

    def test_exact_fns_inn_control_number(self):
        self.assertTrue(valid_inn("0229951687"))
        self.assertFalse(valid_inn("0229951688"))
        self.assertFalse(valid_inn("022995168"))  # invalid length

    def test_quota_and_excluded_inns(self):
        rows = [
            {"inn": "0229951687", "employee_count": "15", "employee_year": "2024"},
            {"inn": "0229951743", "employee_count": "16", "employee_year": "2024"},
            {"inn": "0229953998", "employee_count": "51", "employee_year": "2024"},
            {"inn": "0229954230", "employee_count": "1", "employee_year": "2024"},
        ]
        selected = {}
        ingest_records(rows, year=2024, snapshot="2025-08-10", url="https://file.nalog.ru/x",
                       member="a.xml", digest="a"*64, quotas={"S1": 1, "S2": 1, "S3": 1},
                       excluded={"0229954230"}, selected=selected, conflicts=set())
        self.assertEqual(selected_counts(selected), {"S1": 1, "S2": 1, "S3": 1})
        self.assertTrue(fulfilled(selected, {"S1": 1, "S2": 1, "S3": 1}))
        self.assertNotIn("0229954230", selected)

    def test_rejects_nonpositive_and_wrong_year(self):
        selected = {}
        ingest_records([
            {"inn": "0229951687", "employee_count": 0, "employee_year": 2024},
            {"inn": "0229951743", "employee_count": 16, "employee_year": 2023},
        ], year=2024, snapshot="2025-08-10", url="x", member="a.xml",
            digest="a"*64, quotas={"S1": 1,"S2": 1,"S3": 1},
            excluded=set(), selected=selected, conflicts=set())
        self.assertEqual(len(selected), 0)

    def test_conflicting_headcount_excluded(self):
        selected, conflicts = {}, set()
        kwargs = dict(year=2024, snapshot="2025-08-10", url="x",
                      member="a.xml", digest="a"*64,
                      quotas={"S1": 1,"S2": 1,"S3": 1}, excluded=set(),
                      selected=selected, conflicts=conflicts)
        ingest_records([{"inn": "0229951687", "employee_count": 14,
                         "employee_year": 2024}], **kwargs)
        ingest_records([{"inn": "0229951687", "employee_count": 15,
                         "employee_year": 2024}], **kwargs)
        self.assertEqual(selected, {})
        self.assertEqual(conflicts, {"0229951687"})

    def test_report_and_csv(self):
        selected = {}
        ingest_records([{"inn": "0229951687", "employee_count": 15,
                         "employee_year": 2024}], year=2024,
            snapshot="2025-08-10", url="https://file.nalog.ru/x",
            member="a.xml", digest="a"*64,
            quotas={"S1": 1,"S2": 0,"S3": 0}, excluded=set(),
            selected=selected, conflicts=set())
        with tempfile.TemporaryDirectory() as root:
            output = Path(root)
            identity = {"quotas": {"S1": 1,"S2": 0,"S3": 0}, "reporting_year":2024}
            write_outputs(output, selected, identity, total_members=10,
                          processed={"a.xml"}, examined=1,bytes_read=100,
                          rejected=0,oversized=0,conflicts=set(),stopped_reason="quotas_met")
            self.assertTrue((output / "anchor_employers.csv").is_file())
            self.assertEqual((output / "inns.txt").read_text(encoding="utf-8").strip(), "0229951687")
            import json
            manifest=json.loads((output / 'provenance.json').read_text(encoding='utf-8'))
            self.assertTrue(manifest['quotas_met'])
            self.assertFalse(manifest['full_archive_scanned'])
            self.assertFalse(manifest['training_approved'])


if __name__ == "__main__":
    unittest.main()
