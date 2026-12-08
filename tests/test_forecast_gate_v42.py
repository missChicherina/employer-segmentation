from datetime import date
from services.forecast_gate_v42 import band, transition_candidates, payroll_candidates, transition_experiment
import pytest


def test_band_thresholds():
    assert [band(x) for x in [None,0,1,15,16,50,51]] == [None,'NO_EMPLOYEES','S1','S1','S2','S2','S3']


def item(inn,year,n,snap=None):
    return {'inn':inn, 'employee_year':year,'employee_count':n,
            'snapshot_date':snap or date(year+1,11,10),'region_code':'50','okved_code':'46.90'}


def test_three_years_need_fourth_for_temporal_holdout():
    obs=[item('a',2022,1),item('a',2023,22),item('a',2024,75)]
    a=transition_candidates(obs)
    assert a['eligible_samples']==1
    assert a['samples'][0]['target_band']=='S3'
    assert not a['training_allowed']


def test_same_year_publications_are_not_transition():
    a=transition_candidates([item('a',2025,2,date(2026,10,10)), item('a',2025,2,date(2026,11,10))])
    assert a['eligible_samples']==0
    assert a['duplicate_publications_ignored']==1


def test_conflict_excluded():
    obs=[item('a',2022,1),item('a',2023,2),item('a',2023,20),item('a',2024,30)]
    a=transition_candidates(obs)
    assert a['eligible_samples']==0
    assert a['conflicting_employer_years_excluded']==1


def test_zero_payroll_data_is_blocked():
    a=payroll_candidates([])
    assert a['total_eligible']==0 and not a['training_allowed']


def test_demo_and_unverified_excluded():
    row={'inn':'a','scenario':'PAYROLL','status':'WON','contact_date':'2026-10-01',
         'result_date':'2026-10-10','snapshot_date':'2026-09-01',
         'source_review':'REVIEWED','features_verified_prior':True,'is_demo':True}
    assert payroll_candidates([row])['total_eligible']==0
    row['is_demo']=False;row['features_verified_prior']=False
    assert payroll_candidates([row])['total_eligible']==0


def test_repeat_inn_excluded():
    r={'inn':'a','scenario':'PAYROLL','status':'WON','contact_date':'2026-10-01',
       'result_date':'2026-10-10','snapshot_date':'2026-09-01',
       'source_review':'REVIEWED','features_verified_prior':True,'is_demo':False,
       'result_document_ref':'CRM-reviewed-document'}
    a=payroll_candidates([r,dict(r)])
    assert a['total_eligible']==0


def test_training_blocked_instead_of_imaginary_accuracy():
    with pytest.raises(ValueError,match='Обучение запрещено'):
        transition_experiment(transition_candidates([]))


def test_no_leakage_when_future_snapshot_precedes_features():
    a=transition_candidates([item('a',2022,1,date(2026,10,20)),
                            item('a',2023,20,date(2026,11,10)),
                            item('a',2024,90,date(2026,11,1))])
    assert a['eligible_samples']==0


def test_nonpositive_triplets_are_not_s1_s2_s3():
    a=transition_candidates([item('a',2022,0),item('a',2023,10),item('a',2024,20)])
    assert a['eligible_samples']==0
    assert a['nonpositive_triplets_excluded']==1


def test_payroll_with_verified_small_sample_still_blocked():
    a=payroll_candidates([{'inn':'1234567890','scenario':'PAYROLL', 'status':'WON',
       'is_demo':False, 'source_review':'REVIEWED',
       'features_verified_prior':True, 'contact_date':'2026-10-01',
       'result_date':'2026-10-05','snapshot_date':'2026-09-01',
       'result_document_ref':'CRM-approved-001'}])
    assert a['total_eligible']==1
    assert not a['training_allowed']
    assert any('100' in reason for reason in a['blockers'])


def test_unverified_transition_provenance_blocks_even_multiple_valid_years():
    obs=[]
    for idx in range(45):
        inn=f'{idx:010d}'
        obs += [item(inn,2020,2),item(inn,2021,10),item(inn,2022,20),item(inn,2023,30)]
    report=transition_candidates(obs)
    assert report['eligible_samples']==90
    assert report['split']['train_count']==45
    assert report['split']['test_count']==45
    assert report['training_allowed'] is False
    assert any('доступности' in r for r in report['split']['reasons'])


def test_payroll_outcome_requires_result_document():
    candidate={'inn':'0000000001','scenario':'PAYROLL','status':'WON',
        'is_demo':False,'source_review':'REVIEWED',
        'features_verified_prior':True,'contact_date':'2026-10-01',
        'result_date':'2026-10-05','snapshot_date':'2026-09-01'}
    report=payroll_candidates([candidate])
    assert report['total_eligible']==0
    assert report['excluded']['нет проверки документального основания']==1
