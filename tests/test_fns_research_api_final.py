import json
import csv
from api import fns_research as api

def test_no_panel_is_clear(tmp_path,monkeypatch):
    monkeypatch.setattr(api,'ROOT',tmp_path)
    assert api.summary()['status']=='not_collected'

def test_panel_summary_and_aggregate_experiment(tmp_path,monkeypatch):
    monkeypatch.setattr(api,'ROOT',tmp_path)
    (tmp_path/'provenance.json').write_text(json.dumps(dict(reporting_years_requested=[2022,2023,2024,2025],
        archive_reports=[dict(reporting_year=y,snapshot_date=f'{y+1}-08-10',found=30,requested=30,complete_scan=True) for y in range(2022,2026)])),encoding='utf-8')
    with (tmp_path/'panel.csv').open('w',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=['inn','employee_year','snapshot_date','employee_count'],delimiter=';')
        w.writeheader()
        for year in range(2022,2026):
            for j in range(30): w.writerow(dict(inn=f'{j:010d}',employee_year=year,snapshot_date=f'{year+1}-08-10',employee_count=10+j))
    (tmp_path/'transition_experiment.json').write_text(json.dumps(dict(status='retrospective_research_only',models=[dict(model='Dummy',macro_f1=0.2,balanced_accuracy=0.33)],source_audit={'inn':'secret'})))
    response=api.summary()
    assert response['status']=='audited'
    assert response['audit']['structural_readiness']
    assert response['experiment']['models'][0]['macro_f1']==0.2
    assert 'source_audit' not in response['experiment']
