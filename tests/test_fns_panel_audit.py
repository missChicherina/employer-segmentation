from pathlib import Path
import csv
import json
import pytest
from services.fns_panel_audit import audit_panel


def build(tmp_path, years=(2022, 2023, 2024, 2025), count=35, omit=(), complete=True):
    years = list(years)
    reports = []
    for y in years:
        if y not in omit:
            reports.append(dict(reporting_year=y,snapshot_date=f'{y+1}-08-10',complete_scan=complete,
                                requested=count,found=count))
    meta = dict(reporting_years_requested=years, archive_reports=reports)
    (tmp_path/'provenance.json').write_text(json.dumps(meta), encoding='utf-8')
    with (tmp_path/'panel.csv').open('w', encoding='utf-8',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=['inn','employee_year','snapshot_date','employee_count'],delimiter=';')
        writer.writeheader()
        for y in years:
            if y in omit:
                continue
            for j in range(count):
                writer.writerow(dict(inn=f'{j:010d}',employee_year=y,snapshot_date=f'{y+1}-08-10', employee_count=j+1))
    return audit_panel(tmp_path/'panel.csv',tmp_path/'provenance.json')


def test_four_years_two_anchor_periods(tmp_path):
    r=build(tmp_path)
    assert r['unique_employers']==35
    assert r['three_year_examples_by_anchor_year']=={'2023':35,'2024':35}
    assert r['candidate_train_examples']==35
    assert r['candidate_test_examples']==35
    assert r['structural_readiness'] is True
    assert r['model_training_approved'] is False


def test_three_year_history_cannot_evaluate_separate_year(tmp_path):
    r=build(tmp_path,years=(2022,2023,2024))
    assert r['structural_readiness'] is False
    assert r['candidate_train_examples']==0
    assert r['candidate_test_examples']==35


def test_missing_year_is_not_silently_accepted(tmp_path):
    r=build(tmp_path,omit=(2023,))
    assert r['missing_archive_years']==[2023]
    assert r['three_year_examples_by_anchor_year']=={}


def test_partial_archive_cannot_prove_absence(tmp_path):
    r=build(tmp_path,complete=False)
    assert r['structural_readiness'] is False
    assert len(r['incomplete_archive_scans'])==4


def test_inconsistent_snapshot_is_rejected(tmp_path):
    build(tmp_path)
    file=tmp_path/'panel.csv'
    txt=file.read_text()
    file.write_text(txt.replace('2023-08-10','2023-07-10',1))
    r=audit_panel(file,tmp_path/'provenance.json')
    assert r['invalid_rows_count']==1
    assert r['structural_readiness'] is False


def test_missing_metadata_fails_closed(tmp_path):
    (tmp_path/'provenance.json').write_text('{}')
    (tmp_path/'panel.csv').write_text('inn;employee_year;snapshot_date;employee_count\n')
    with pytest.raises(ValueError,match='отчетов'):audit_panel(tmp_path/'panel.csv',tmp_path/'provenance.json')
