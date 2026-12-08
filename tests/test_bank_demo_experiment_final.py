"""Separates simulated bank outcomes from real CRM, with temporal split."""
from fastapi import FastAPI
from fastapi.testclient import TestClient
from services.bank_synthetic_experiment import generate_synthetic,run_synthetic_experiment
from api.bank_demo_experiment import router


def test_synthetic_rows_never_contain_real_inns_or_crm_documents():
    rows=generate_synthetic('PAYROLL')
    assert len(rows)==900
    assert all(r['is_synthetic'] for r in rows)
    assert all(r['synthetic_id'].startswith('DEMO-PAYROLL-') for r in rows)
    assert all(r['features_available_at']<r['contact_date'] for r in rows)
    assert all('inn' not in r and 'document_ref' not in r for r in rows)


def test_both_models_train_and_temporally_evaluate():
    for scenario in ('PAYROLL','B2B'):
        report=run_synthetic_experiment(scenario)
        assert report['synthetic_only']
        assert report['real_bank_quality_measured'] is False
        assert report['production_training_approved'] is False
        assert report['train_count']+report['test_count']==report['dataset_size']
        assert len(report['scores'])==3
        assert all(0<=x['macro_f1']<=1 for x in report['scores'])
        assert all(0<=x['balanced_accuracy']<=1 for x in report['scores'])
        assert all(sum(x['confusion'].values())==report['test_count'] for x in report['scores'])


def test_api_is_read_only_and_rejects_wrong_scenario():
    app=FastAPI();app.include_router(router)
    client=TestClient(app)
    resp=client.get('/api/bank-demo/PAYROLL/experiment')
    assert resp.status_code==200,resp.text
    assert 'SYNTHETIC_GENERATED'==resp.json()['origin']
    assert client.get('/api/bank-demo/INVALID/experiment').status_code==422
