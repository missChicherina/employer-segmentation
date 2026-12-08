import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from api.data03_ml import router
from services.data03_ml import run, features

@pytest.mark.parametrize('scenario',['B2B','PAYROLL','TRANSITIONS'])
def test_data03_real_fit(scenario):
    r=run(scenario,'9908000019')
    assert r['production_approved'] is False
    assert r['train_count']>=30 and r['test_count']>=30
    assert len(r['predictions'])==3
    for s in r['scores']:
        assert 0<=s['macro_f1']<=1
        assert sum(map(sum,s['confusion_matrix']))==r['test_count']
    if scenario=='TRANSITIONS':
        assert r['scores'][0]['model']=='Сохранение сегмента'
        assert r['train_period']=='2023 → 2024'

def test_missing_not_zero():
    a={'employee_count':'','region_code':'77','okved_code':'62'}
    assert features(a)['headcount_missing']==1
    assert features({**a,'employee_count':'0'})['headcount_missing']==0

def test_invalid_api():
    app=FastAPI();app.include_router(router);client=TestClient(app)
    assert client.get('/api/data03/B2B/experiment?inn=123').status_code==422
    assert client.get('/api/data03/B2B/experiment?inn=0000000000').status_code==422
    assert client.get('/api/data03/UNKNOWN/experiment').status_code==422

def test_provenance_match():
    from services.data03_db import verify_snapshot
    from services.data03_ml import indexed
    expected=indexed('2025_employers.csv')
    verify_snapshot(expected,expected)
    changed={k:dict(v) for k,v in expected.items()}; changed['9908000019']['employee_count']='999'
    with pytest.raises(ValueError): verify_snapshot(changed,expected)
