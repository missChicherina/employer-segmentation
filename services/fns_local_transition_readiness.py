"""Read-only research diagnostics for the archived FNS transition panel.

This adapter never treats a CSV, an archive filename or a local audit as proof
of point-in-time feature availability.  It intentionally cannot approve ML.
The PostgreSQL business-history adapter remains a separate data source.
"""
from __future__ import annotations

import csv
import json
from datetime import date
from pathlib import Path

from services.fns_panel_audit import audit_panel
from services.forecast_gate_v42 import transition_candidates

REQUIRED = {'inn', 'employee_year', 'employee_count', 'snapshot_date'}


def _blocked_report(reason: str) -> dict:
    """Keep the readiness API usable even if the local panel is incomplete."""
    return {
        'source_type': 'local_fns_research',
        'eligible_samples': 0,
        'unique_employers': 0,
        'duplicate_publications_ignored': 0,
        'reporting_years': [],
        'panel_employers': 0,
        'employers_by_year': {},
        'candidate_train_examples': 0,
        'candidate_test_examples': 0,
        'three_year_examples_by_anchor_year': {},
        'incomplete_archive_scans': [],
        'split': {
            'train_count': 0,
            'test_count': 0,
            'test_period': None,
            'provenance_verified': False,
            'ready': False,
            'reasons': [reason],
        },
        'training_allowed': False,
        'note': 'Исторический исследовательский источник не готов для обучения.',
    }


def local_transition_readiness(directory: Path) -> dict:
    """Audit the fixed local directory, then calculate conservative triplets.

    Return only aggregated diagnostics. Employer identifiers and raw samples
    never leave this function; all ML endpoints stay gated.
    """
    directory = Path(directory)
    panel = directory / 'panel.csv'
    provenance = directory / 'provenance.json'
    if not panel.is_file() or not provenance.is_file():
        return _blocked_report('Отсутствует panel.csv или provenance.json исторической панели ФНС.')

    try:
        audit = audit_panel(panel, provenance)
        metadata = json.loads(provenance.read_text(encoding='utf-8-sig'))
        valid_publications = {(int(report['reporting_year']), report['snapshot_date'])
                              for report in metadata['archive_reports']}
        rows = []
        with panel.open(encoding='utf-8-sig', newline='') as stream:
            reader = csv.DictReader(stream, delimiter=';')
            if not reader.fieldnames or not REQUIRED.issubset(reader.fieldnames):
                raise ValueError('В панели отсутствуют обязательные столбцы.')
            for row in reader:
                try:
                    year = int(row['employee_year'])
                    count = int(row['employee_count'])
                    # No value from the CSV can turn this flag on.  The offline
                    # audit does not attest dates of publication of features.
                    snapshot = date.fromisoformat(row['snapshot_date']).isoformat()
                    inn = (row.get('inn') or '').strip()
                    if (count < 0 or len(inn) != 10 or not inn.isdigit()
                            or (year, snapshot) not in valid_publications):
                        continue
                    rows.append({
                        'inn': inn,
                        'employee_year': year,
                        'employee_count': count,
                        'snapshot_date': row['snapshot_date'],
                        'region_code': row.get('region_code') or '',
                        'okved_code': row.get('okved_code') or '',
                        'features_verified_prior': False,
                    })
                except (ValueError, KeyError, TypeError):
                    # The audit reports invalid rows explicitly, and the gate
                    # blocks training for all locally sourced data regardless.
                    continue
        result = transition_candidates(rows)
    except (OSError, UnicodeError, ValueError, TypeError, KeyError, csv.Error) as exc:
        return _blocked_report('Невозможно проверить локальную историю ФНС: ' + str(exc))

    result['source_type'] = 'local_fns_research'
    result['panel_employers'] = audit['unique_employers']
    result['employers_by_year'] = audit['employers_by_year']
    result['candidate_train_examples'] = audit['candidate_train_examples']
    result['candidate_test_examples'] = audit['candidate_test_examples']
    result['three_year_examples_by_anchor_year'] = audit['three_year_examples_by_anchor_year']
    result['incomplete_archive_scans'] = audit['incomplete_archive_scans']
    # These are potential examples by calendar year; eligible_samples applies
    # additional positivity and publication-order checks.
    reasons = list(dict.fromkeys([
        *result['split']['reasons'],
        *audit['blockers'],
    ]))
    result['split']['reasons'] = reasons
    result['split']['ready'] = False
    result['training_allowed'] = False
    result['note'] = (
        'Исследовательская история ФНС. Числа описывают наблюдаемые данные; '
        'неполный поиск не подтверждает отсутствие ИНН. '
        'Доступность признаков на дату прогноза независимо не установлена. '
        'Обучение через этот источник запрещено.'
    )
    # The result has no need to carry private training examples into the API.
    result.pop('samples', None)
    result['split'].pop('train', None)
    result['split'].pop('test', None)
    return result
