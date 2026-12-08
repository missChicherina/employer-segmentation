"""Offline regression tests for standard/stratified FNS 2024 anchor merge."""
from __future__ import annotations

import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts.merge_fns_anchor_history import anchor_report, main
from services.fns_scan_transport import checkpoint_key

URL = 'https://file.nalog.ru/opendata/7707329152-rsmp/data-10082025-structure-10062025.zip'


def fixture(folder: Path, stratified: bool) -> tuple[Path, dict]:
    anchor = folder / 'anchor'
    anchor.mkdir()
    rows = [
        dict(inn='7707329152', employee_count='10', research_segment='S1'),
        dict(inn='7707083893', employee_count='40', research_segment='S2'),
    ]
    for r in rows:
        r.update(name='Учебная тестовая запись', employee_year='2024',
                 snapshot_date='2025-08-10', source_url=URL,
                 source_member='data.xml', source_member_sha256='a'*64,
                 sme_category='MICRO', region_code='77', okved_code='62.01')
    keys = sorted(set().union(*(r.keys() for r in rows)))
    with (anchor / 'anchor_employers.csv').open('w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader(); w.writerows(rows)
    (anchor / 'inns.txt').write_text('7707329152\n7707083893\n', encoding='utf-8')
    meta = dict(reporting_year=2024, snapshot_date='2025-08-10',
                source_url=URL, found=2, xml_members_total=7188,
                xml_members_read=7)
    if stratified:
        meta.update(quotas={'S1':1,'S2':1,'S3':0},
                    by_segment={'S1':1,'S2':1,'S3':0}, quotas_met=True,
                    sample_design='Purposive S2/S3 oversampling')
    else:
        meta.update(target=2, sampling_note='Original anchor')
    (anchor / 'provenance.json').write_text(json.dumps(meta), encoding='utf-8')
    return anchor, meta


class MergeAnchorCompatTests(unittest.TestCase):
    def test_stratified_anchor_merges_without_target(self):
        with TemporaryDirectory() as td:
            p = Path(td)
            anchor, meta = fixture(p, stratified=True)
            output = p / 'result'
            code = main(['--anchor', str(anchor), '--history', str(p / 'no_history'), '--output', str(output)])
            self.assertEqual(code, 0)
            with (output / 'panel.csv').open(encoding='utf-8-sig', newline='') as f:
                rows = list(csv.DictReader(f, delimiter=';'))
            self.assertEqual(len(rows),2)
            report=json.loads((output / 'provenance.json').read_text(encoding='utf-8'))
            self.assertFalse(report['training_approved'])
            self.assertEqual(report['archive_reports'][0]['selection_quotas'], meta['quotas'])
            self.assertIn('oversampling',report['archive_reports'][0]['sample_design'])

    def test_original_anchor_still_works(self):
        with TemporaryDirectory() as td:
            anchor, _ = fixture(Path(td), stratified=False)
            report, inns = anchor_report(anchor)
            self.assertEqual(len(inns),2)
            self.assertEqual(report['requested'],2)

    def test_stratified_anchor_with_one_historical_year(self):
        with TemporaryDirectory() as td:
            base = Path(td)
            anchor, _ = fixture(base, stratified=True)
            history = base / 'history'
            history.mkdir()
            url = 'https://file.nalog.ru/opendata/7707329152-rsmp/data-10082024-structure-10062023.zip'
            report = dict(reporting_year=2023, snapshot_date='2024-08-10',
                          source_url=url, found=1, complete_scan=False,
                          requested=2, xml_members_total=6994, xml_members_read=5)
            meta = dict(cohort_size=2, reporting_years_requested=[2023],
                        archive_reports=[report], archive_errors=[])
            (history / 'provenance.json').write_text(json.dumps(meta),encoding='utf-8')
            with (history / 'panel.csv').open('w',encoding='utf-8-sig',newline='') as f:
                fields=['inn','employee_year','snapshot_date','employee_count','name','source_member']
                w=csv.DictWriter(f,fieldnames=fields,delimiter=';');w.writeheader()
                w.writerow(dict(inn='7707329152',employee_year=2023,
                                snapshot_date='2024-08-10',employee_count=9,
                                name='Учебная запись',source_member='some.xml'))
            ck = history / 'checkpoints';ck.mkdir()
            key=checkpoint_key(url,'2024-08-10',{'7707329152','7707083893'})
            (ck / '2023.json').write_text(json.dumps({'key':key}),encoding='utf-8')
            output=base / 'panel'
            self.assertEqual(main(['--anchor',str(anchor), '--history',str(history),
                                   '--output',str(output)]),0)
            with (output / 'panel.csv').open(encoding='utf-8-sig',newline='') as f:
                rows=list(csv.DictReader(f,delimiter=';'))
            self.assertEqual(len(rows),3)
            self.assertEqual({r['employee_year'] for r in rows},{'2023','2024'})
            summary=json.loads((output / 'provenance.json').read_text(encoding='utf-8'))
            self.assertEqual(summary['panel_summary']['distinct_inns'],2)
            self.assertFalse(summary['training_approved'])

    def test_bad_segment_not_silently_accepted(self):
        with TemporaryDirectory() as td:
            anchor, _ = fixture(Path(td), stratified=True)
            csvpath = anchor / 'anchor_employers.csv'
            with csvpath.open(encoding='utf-8-sig',newline='') as f:
                rows=list(csv.DictReader(f)); keys=list(rows[0])
            rows[0]['research_segment']='S3'
            with csvpath.open('w',encoding='utf-8-sig',newline='') as f:
                w=csv.DictWriter(f,fieldnames=keys);w.writeheader();w.writerows(rows)
            with self.assertRaisesRegex(ValueError,'Сегмент стратифицированной'):
                anchor_report(anchor)

    def test_partial_stratified_anchor_rejected(self):
        with TemporaryDirectory() as td:
            anchor, meta = fixture(Path(td), stratified=True)
            meta['quotas']['S2'] = 2
            (anchor / 'provenance.json').write_text(json.dumps(meta),encoding='utf-8')
            with self.assertRaisesRegex(ValueError,'Размер опорной группы'):
                anchor_report(anchor)


if __name__ == '__main__':
    unittest.main()
