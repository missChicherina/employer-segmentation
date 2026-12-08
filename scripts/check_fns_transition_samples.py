"""Reconcile FNS panel audit triplets with conservative transition readiness.

Read-only for source panel and provenance. Produces a separate diagnostic report.
No database access, no ML training, no change to feature availability evidence.
"""
from __future__ import annotations

import argparse
import csv
import json
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from services.fns_panel_audit import audit_panel
from services.fns_local_transition_readiness import local_transition_readiness
from services.forecast_gate_v42 import transition_candidates

REQUIRED = {'inn', 'employee_year', 'employee_count', 'snapshot_date'}
ELIGIBLE_COLUMNS = [
    'inn', 'anchor_year', 'previous_count', 'current_count', 'previous_band',
    'current_band', 'target_band', 'features_available_at', 'target_available_at',
]
EXCLUDED_COLUMNS = [
    'inn', 'anchor_year', 'reason', 'previous_count', 'current_count',
    'target_count', 'previous_snapshot', 'current_snapshot', 'target_snapshot',
]


def load_model_rows(directory: Path) -> list[dict]:
    """Use exactly the row acceptance rules in the existing UI-16 local adapter."""
    metadata = json.loads((directory / 'provenance.json').read_text(encoding='utf-8-sig'))
    valid_publications = {
        (int(report['reporting_year']), report['snapshot_date'])
        for report in metadata['archive_reports']
    }
    rows = []
    with (directory / 'panel.csv').open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream, delimiter=';')
        if not reader.fieldnames or not REQUIRED.issubset(reader.fieldnames):
            raise ValueError('В panel.csv отсутствуют обязательные столбцы.')
        for row in reader:
            try:
                year = int(row['employee_year'])
                count = int(row['employee_count'])
                snapshot = date.fromisoformat(row['snapshot_date']).isoformat()
                inn = (row.get('inn') or '').strip()
                if (count < 0 or len(inn) != 10 or not inn.isdigit()
                        or (year, snapshot) not in valid_publications):
                    continue
                rows.append({
                    'inn': inn, 'employee_year': year, 'employee_count': count,
                    'snapshot_date': snapshot,
                    'region_code': row.get('region_code') or '',
                    'okved_code': row.get('okved_code') or '',
                    'features_verified_prior': False,
                })
            except (ValueError, KeyError, TypeError):
                continue
    return rows


def reconcile(directory: Path) -> tuple[dict, list[dict]]:
    directory = Path(directory)
    audit = audit_panel(directory / 'panel.csv', directory / 'provenance.json')
    readiness = local_transition_readiness(directory)
    if readiness['source_type'] != 'local_fns_research':
        raise ValueError('UI-16 не прочитал локальную исследовательскую панель.')
    rows = load_model_rows(directory)
    model = transition_candidates(rows)
    # Collapse duplicate publications exactly as transition_candidates does.
    observations = defaultdict(lambda: defaultdict(list))
    for row in rows:
        year = row['employee_year']
        snap = date.fromisoformat(row['snapshot_date'])
        if year >= snap.year + 1:
            continue
        observations[row['inn']][year].append(row)
    canonical = {}
    for inn, years in observations.items():
        for year, group in years.items():
            if len({r['employee_count'] for r in group}) != 1:
                continue
            canonical[(inn, year)] = min(group, key=lambda x: x['snapshot_date'])

    included = {(s['inn'], s['anchor_year']) for s in model['samples']}
    accepted = Counter()
    accepted_keys = set()
    excluded_by_reason = Counter()
    preliminary = Counter()
    excluded_rows = []
    for (inn, year), current in sorted(canonical.items()):
        prev, future = canonical.get((inn, year - 1)), canonical.get((inn, year + 1))
        if prev is None or future is None:
            continue
        preliminary[str(year)] += 1
        reason = None
        if min(prev['employee_count'], current['employee_count'], future['employee_count']) <= 0:
            reason = 'Нулевая численность хотя бы в одном году'
        elif future['snapshot_date'] <= max(prev['snapshot_date'], current['snapshot_date']):
            reason = 'Целевая публикация не позже публикаций признаков'
        if reason is None:
            accepted[str(year)] += 1
            accepted_keys.add((inn, year))
            if (inn, year) not in included:
                raise ValueError(f'Расхождение с модельным фильтром для ИНН {inn}, год {year}.')
        else:
            if (inn, year) in included:
                raise ValueError(f'Исключенный пример вошел в модель: ИНН {inn}, год {year}.')
            excluded_by_reason[reason] += 1
            excluded_rows.append({
                'inn': inn, 'anchor_year': year, 'reason': reason,
                'previous_count': prev['employee_count'],
                'current_count': current['employee_count'],
                'target_count': future['employee_count'],
                'previous_snapshot': prev['snapshot_date'],
                'current_snapshot': current['snapshot_date'],
                'target_snapshot': future['snapshot_date'],
            })
    preliminary_total = sum(preliminary.values())
    eligible_total = sum(accepted.values())
    expected_preliminary = audit['candidate_train_examples'] + audit['candidate_test_examples']
    if preliminary_total != expected_preliminary:
        raise ValueError(f'Не совпадает число предварительных примеров: {preliminary_total} и {expected_preliminary}.')
    if eligible_total != readiness['eligible_samples'] or eligible_total != model['eligible_samples']:
        raise ValueError('Не совпадает число примеров UI-16 и независимой проверки.')
    if accepted_keys != included:
        raise ValueError('Состав примеров UI-16 отличается от проверенного.')
    if len(excluded_rows) != (model['nonpositive_triplets_excluded'] + model['publication_order_excluded']):
        raise ValueError('Причины исключения не соответствуют счетчикам модели.')
    if model['unique_employers'] != readiness['unique_employers']:
        raise ValueError('Не совпадает число работодателей с последовательностями.')

    summary = {
        'source': 'local_fns_research',
        'requested_years': audit['requested_reporting_years'],
        'employers_in_panel': audit['unique_employers'],
        'preliminary_triplets': preliminary_total,
        'preliminary_by_anchor_year': dict(sorted(preliminary.items())),
        'eligible_triplets': eligible_total,
        'eligible_by_anchor_year': dict(sorted(accepted.items())),
        'employers_with_eligible_triplets': model['unique_employers'],
        'excluded_triplets': len(excluded_rows),
        'excluded_by_reason': dict(sorted(excluded_by_reason.items())),
        'nonpositive_triplets_excluded': model['nonpositive_triplets_excluded'],
        'publication_order_excluded': model['publication_order_excluded'],
        'invalid_panel_rows': audit['invalid_rows_count'],
        'conflicting_employer_years': audit['conflicting_employer_years'],
        'incomplete_archive_scans': audit['incomplete_archive_scans'],
        'training_allowed': False,
        'note': ('Эти показатели описывают отбор исторических последовательностей. '
                 'Неполнота архивов и отсутствие независимой проверки времени доступности '
                 'признаков по-прежнему запрещают обучение.'),
    }
    return summary, excluded_rows


def main(argv=None):
    parser = argparse.ArgumentParser(description='Сверка 150 предварительных примеров ФНС с 140 пригодными для анализа последовательностями')
    parser.add_argument('--directory', type=Path, default=Path('data/historical_cohort'))
    parser.add_argument('--output', type=Path, default=Path('data/fns_transition_check'))
    args = parser.parse_args(argv)
    if args.output.resolve() == args.directory.resolve():
        parser.error('Каталог отчета должен отличаться от каталога исходной панели.')
    summary, excluded = reconcile(args.directory)
    accepted_samples = transition_candidates(load_model_rows(args.directory))['samples']
    if len(accepted_samples) != summary['eligible_triplets']:
        raise ValueError('Несовпадение принятых примеров после повторной проверки.')
    args.output.mkdir(parents=True, exist_ok=True)
    with (args.output / 'excluded_triplets.csv').open('w', encoding='utf-8-sig', newline='') as file:
        writer = csv.DictWriter(file, fieldnames=EXCLUDED_COLUMNS, delimiter=';')
        writer.writeheader()
        writer.writerows(excluded)
    with (args.output / 'eligible_triplets.csv').open('w', encoding='utf-8-sig', newline='') as file:
        writer = csv.DictWriter(file, fieldnames=ELIGIBLE_COLUMNS, extrasaction='ignore', delimiter=';')
        writer.writeheader()
        writer.writerows(accepted_samples)
    (args.output / 'summary.json').write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f"Предварительных последовательностей: {summary['preliminary_triplets']}")
    print(f"После проверки: {summary['eligible_triplets']}")
    print(f"Исключено: {summary['excluded_triplets']}")
    print(f"Работодателей с пригодными последовательностями: {summary['employers_with_eligible_triplets']}")
    print('По опорным годам:')
    for year in sorted(summary['preliminary_by_anchor_year']):
        print(f"  {year}: {summary['preliminary_by_anchor_year'][year]} -> "
              f"{summary['eligible_by_anchor_year'].get(year, 0)}")
    print('Причины исключения:')
    for reason, count in summary['excluded_by_reason'].items():
        print(f'  {reason}: {count}')
    if not summary['excluded_by_reason']:
        print('  Нет исключенных последовательностей')
    print('Обучение: запрещено до независимой проверки происхождения и доступности признаков.')
    print('Отчеты:', args.output / 'summary.json',
          args.output / 'eligible_triplets.csv', args.output / 'excluded_triplets.csv')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
