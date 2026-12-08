"""Temporal ML gate must admit a sufficiently long, verified official panel."""
from datetime import date
from services.forecast_gate_v42 import transition_candidates,transition_experiment


def _panel(inns=45):
    items=[]
    for i in range(inns):
        for year in range(2019,2025):
            # Distinct historical values and at least two different target bands.
            headcount=(4 if i%3==0 else 24 if i%3==1 else 80)+(year-2019)*2
            items.append({'inn':f'{i:010d}','employee_year':year,'employee_count':headcount,
                          'snapshot_date':date(year+1,8,10),'features_verified_prior':True,
                          'region_code':'77','okved_code':'62.01'})
    return items


def test_research_training_can_become_available_on_verified_years():
    audit=transition_candidates(_panel())
    assert audit['training_allowed'],audit['split']['reasons']
    assert audit['split']['train_count']>=30
    assert audit['split']['test_count']>=10
    trained=transition_experiment(audit)
    assert len(trained['scores'])==2
    assert trained['test_count']>=10


def test_unreviewed_target_year_blocks_training():
    panel=_panel()
    for item in panel:
        if item['employee_year']==2024: item['features_verified_prior']=False
    audit=transition_candidates(panel)
    assert audit['training_allowed'] is False
    assert audit['split']['provenance_verified'] is False
