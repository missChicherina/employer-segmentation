from datetime import date
import csv
import json
import pytest
from services.fns_transition_experiment import make_examples,run_experiment

def make_rows(n=40,years=(2022,2023,2024,2025)):
    rows=[]
    for j in range(n):
        inn=f'{j:010d}'
        for i,y in enumerate(years):
            rows.append(dict(inn=inn,employee_year=y,snapshot_date=f'{y+1}-08-10',
                 employee_count=(j % 4+1)*10+(i*(j%3)*7),region_code=str(50+j%4),okved_code='62.01'))
    return rows

def test_examples_use_only_previous_year_features():
    rows=make_rows(1)
    e=make_examples(rows)
    assert len(e)==2
    assert e[0]['target_year']==2024
    assert e[0]['past_count']==10 and e[0]['current_count']==10
    assert e[0]['target_segment']=='S1'

def test_no_repetition_as_extra_year():
    rows=make_rows(1,(2022,2023,2024))
    rows.append(dict(rows[-1],snapshot_date='2025-09-10'))
    assert len(make_examples(rows))==1

def test_conflicting_same_year_removed():
    rows=make_rows(1,(2022,2023,2024))
    rows.append(dict(rows[-1],employee_count=55))
    assert make_examples(rows)==[]

def test_real_temporal_training_retrospective(tmp_path):
    rows=make_rows()
    with (tmp_path/'panel.csv').open('w',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=rows[0].keys(),delimiter=';');w.writeheader();w.writerows(rows)
    reports=[dict(reporting_year=y,snapshot_date=f'{y+1}-08-10',found=40,requested=40,complete_scan=True) for y in (2022,2023,2024,2025)]
    (tmp_path/'provenance.json').write_text(json.dumps(dict(reporting_years_requested=[2022,2023,2024,2025],archive_reports=reports)))
    result=run_experiment(tmp_path/'panel.csv',tmp_path/'provenance.json')
    assert result['production_approved'] is False
    assert result['train_target_years']==[2024] and result['test_target_year']==2025
    assert len(result['models'])==3
    assert result['train_examples']==result['test_examples']==40
