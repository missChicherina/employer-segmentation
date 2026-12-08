"""Run: python -m unittest tests.test_fns_transition_exclusions_report"""
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from scripts.check_fns_transition_samples import main, reconcile


class TestFNSReconciliation(TestCase):
    @staticmethod
    def write_fixture(base: Path, corrupt=False):
        snaps = {2022: '2023-08-10', 2023: '2024-08-10',
                 2024: '2025-08-10', 2025: '2026-08-10'}
        hist = {
            '1234567890': {2022: 12, 2023: 13, 2024: 16, 2025: 17},
            '1234567891': {2022: 0, 2023: 10, 2024: 11},
            '1234567892': {2023: 3, 2024: 4, 2025: 5},
        }
        with (base / 'panel.csv').open('w', encoding='utf-8-sig', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=['inn','employee_year','employee_count', 'snapshot_date'], delimiter=';')
            writer.writeheader()
            for inn, years in hist.items():
                for yr, n in years.items():
                    writer.writerow(dict(inn=inn, employee_year=yr,
                                         employee_count=n if not corrupt else 'INVALID',
                                         snapshot_date=snaps[yr]))
        reports = [{'reporting_year': yr, 'snapshot_date': snap, 'complete_scan': True}
                   for yr, snap in snaps.items()]
        (base / 'provenance.json').write_text(
            json.dumps({'archive_reports': reports,
                        'reporting_years_requested': list(snaps),
                        'archive_errors': []}), encoding='utf-8')

    def test_exact_reconciliation(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            self.write_fixture(base)
            summary, excluded = reconcile(base)
            self.assertEqual(summary['preliminary_triplets'], 4)
            self.assertEqual(summary['eligible_triplets'], 3)
            self.assertEqual(summary['excluded_triplets'], 1)
            self.assertEqual(summary['employers_with_eligible_triplets'], 2)
            self.assertEqual(summary['eligible_by_anchor_year'], {'2023': 1, '2024': 2})
            self.assertEqual(excluded[0]['inn'], '1234567891')
            self.assertEqual(excluded[0]['reason'], 'Нулевая численность хотя бы в одном году')
            self.assertFalse(summary['training_allowed'])
            self.assertEqual(main(['--directory', str(base), '--output', str(base / 'result')]), 0)
            self.assertTrue((base / 'result' / 'excluded_triplets.csv').is_file())
            with (base / 'result' / 'eligible_triplets.csv').open(encoding='utf-8-sig') as file:
                self.assertEqual(len(list(csv.DictReader(file, delimiter=';'))), 3)

    def test_malformed_row_is_reported_by_panel_audit(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            self.write_fixture(base, corrupt=True)
            summary, excluded = reconcile(base)
            self.assertEqual(summary['invalid_panel_rows'], 10)
            self.assertEqual(summary['eligible_triplets'], 0)
            self.assertEqual(excluded, [])


if __name__ == '__main__':
    import unittest
    unittest.main()
