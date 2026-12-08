"""V43: archived observations must carry explicit per-record attestation."""
from datetime import date
from services.forecast_gate_v42 import transition_candidates


def item(year, n, verified=False, inn='0011223344'):
    return {'inn': inn, 'employee_year': year, 'employee_count': n,
            'snapshot_date': date(year + 1, 8, 10),
            'region_code': '50', 'okved_code': '62.01',
            'features_verified_prior': verified}


def test_attested_triplets_are_carried_into_examples():
    r = transition_candidates([item(2021, 4, True), item(2022, 10, True),
                               item(2023, 18, True)])
    assert r['eligible_samples'] == 1
    assert r['samples'][0]['features_verified_prior'] is True
    assert r['split']['provenance_verified'] is True
    assert r['training_allowed'] is False  # still too few periods


def test_unaudited_older_publication_cannot_be_promoted_by_later_duplicate():
    rows = [item(2021, 4, False), item(2022, 10, True), item(2023, 18, True)]
    rows.append({**item(2021, 4, True), 'snapshot_date': date(2022, 9, 10)})
    r = transition_candidates(rows)
    assert r['samples'][0]['features_verified_prior'] is False
    assert r['split']['provenance_verified'] is False


def test_duplicate_reporting_year_not_treated_as_new_period():
    rows = [item(2023, 4), {**item(2023, 4), 'snapshot_date': date(2024, 10, 10)}]
    r = transition_candidates(rows)
    assert r['eligible_samples'] == 0
    assert r['duplicate_publications_ignored'] == 1


def test_partial_attestation_does_not_approve_training():
    rows = []
    for i in range(40):
        for year in (2020,2021,2022,2023):
            rows.append(item(year, 4+i%5, verified=(year != 2021), inn=f'{i:010d}'))
    report = transition_candidates(rows)
    assert report['eligible_samples'] == 80
    assert report['training_allowed'] is False
    assert not report['split']['provenance_verified']
