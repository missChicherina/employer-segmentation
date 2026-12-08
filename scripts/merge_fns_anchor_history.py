"""Merge a verified 2024 FNS anchor cohort with neighboring-year scan results.

Read-only for input directories; creates a new research panel directory.
Does not import data into PostgreSQL or approve ML training.

Run from the project root:
  python -m scripts.merge_fns_anchor_history \
    --anchor data/fns_anchor_2024 \
    --history data/fns_history_anchor_2024 \
    --output data/fns_panel_anchor_2024
"""
from __future__ import annotations

import argparse
import csv
from datetime import date
import json
from pathlib import Path
import re

from services.fns_historical_cohort import merge_cohort_reports
from services.fns_scan_transport import checkpoint_key

PANEL_COLUMNS = [
    'inn', 'name', 'employee_year', 'snapshot_date', 'employee_count',
    'sme_category', 'okved_code', 'region_code', 'source_member', 'features_verified_prior',
]
FNS_URL = 'https://file.nalog.ru/opendata/7707329152-rsmp/'


def load_json(path: Path) -> dict:
    with path.open('r', encoding='utf-8-sig') as file:
        return json.load(file)


def load_csv(path: Path, delimiter: str) -> list[dict]:
    with path.open('r', encoding='utf-8-sig', newline='') as file:
        return list(csv.DictReader(file, delimiter=delimiter))


def validate_year(year: int, snapshot: str):
    publication = date.fromisoformat(snapshot)
    observed_year = publication.year - (1 if publication.month >= 7 else 2)
    if year != observed_year:
        raise ValueError(f'Отчетный год {year} не согласуется с публикацией {snapshot}.')


def anchor_report(anchor_dir: Path):
    manifest = load_json(anchor_dir / 'provenance.json')
    rows = load_csv(anchor_dir / 'anchor_employers.csv', ',')
    inns = [line.strip() for line in (anchor_dir / 'inns.txt').read_text(encoding='utf-8-sig').splitlines() if line.strip()]
    year = int(manifest['reporting_year'])
    snapshot = manifest['snapshot_date']
    url = manifest['source_url']
    validate_year(year, snapshot)
    if year != 2024:
        raise ValueError('Ожидалась опорная когорта за отчетный 2024 год.')
    if not url.startswith(FNS_URL) or not url.endswith('.zip'):
        raise ValueError('Некорректный адрес источника опорной группы.')
    # The original anchor reports "target". The stratified anchor reports
    # per-segment "quotas" instead. Both formats describe the same cohort size.
    if 'target' in manifest:
        expected_size = int(manifest['target'])
    elif isinstance(manifest.get('quotas'), dict):
        quotas = manifest['quotas']
        if set(quotas) != {'S1', 'S2', 'S3'} or any(
            type(value) is not int or value < 0 for value in quotas.values()
        ):
            raise ValueError('Некорректные квоты стратифицированной группы.')
        expected_size = sum(quotas.values())
    else:
        raise ValueError('В отчете опорной группы нет target или quotas.')
    if not 1 <= expected_size <= 1000:
        raise ValueError('Недопустимый размер опорной группы.')
    if not rows or len(rows) != int(manifest['found']) or len(rows) != expected_size:
        raise ValueError('Размер опорной группы не соответствует отчету или квотам.')
    if 'quotas' in manifest:
        actual_counts = {'S1': 0, 'S2': 0, 'S3': 0}
        for row in rows:
            try:
                count = int(row['employee_count'])
            except (KeyError, ValueError, TypeError) as exc:
                raise ValueError('Некорректная численность в опорной группе.') from exc
            band = 'S1' if 1 <= count <= 15 else 'S2' if 16 <= count <= 50 else 'S3' if count > 50 else None
            if band is None or row.get('research_segment') != band:
                raise ValueError('Сегмент стратифицированной записи не соответствует численности.')
            actual_counts[band] += 1
        if actual_counts != manifest['quotas'] or actual_counts != manifest.get('by_segment'):
            raise ValueError('Распределение опорной группы не соответствует квотам в отчете.')
    actual = [r['inn'].strip() for r in rows]
    if len(actual) != len(set(actual)) or set(actual) != set(inns) or len(inns) != len(set(inns)):
        raise ValueError('Список ИНН не соответствует опорному CSV или содержит дубли.')
    observations = []
    for r in rows:
        inn = r['inn'].strip()
        if re.fullmatch(r'\d{10}', inn) is None:
            raise ValueError('В опорной группе есть некорректный формат ИНН.')
        if int(r['employee_year']) != year or r['snapshot_date'] != snapshot or r['source_url'] != url:
            raise ValueError('В опорной группе смешаны отчетные годы или источники.')
        if int(r['employee_count']) <= 0 or not r.get('source_member'):
            raise ValueError('Нет положительной численности или исходного XML у опорной записи.')
        if not re.fullmatch(r'[0-9a-f]{64}', r.get('source_member_sha256', '')):
            raise ValueError('Отсутствует контрольная сумма исходного XML.')
        observations.append({**r, 'employee_year': year, 'employee_count': int(r['employee_count']),
                             'features_verified_prior': False})
    report = {
        'snapshot_date': snapshot,
        'reporting_year': year,
        'requested': len(rows),
        'found': len(rows),
        'missing_in_scanned_xml': 0,
        'all_targets_found': True,
        'complete_scan': True,  # Complete for the 1000 selected INNs, NOT a full ZIP scan.
        'xml_members_total': int(manifest['xml_members_total']),
        'xml_members_read': int(manifest['xml_members_read']),
        'skipped_oversized_members': int(manifest.get('skipped_oversized_members', 0)),
        'invalid_documents': int(manifest.get('rejected_records', 0)),
        'uncompressed_bytes_read': int(manifest.get('uncompressed_bytes_read', 0)),
        'limited': False,
        'source_url': url,
        'transport': 'remote-range',
        'note': 'Все ИНН опорной группы найдены в указанной публикации. Полный ZIP не просмотрен.',
        'sample_design': manifest.get('sample_design', manifest.get('sampling_note', '')),
        'selection_quotas': manifest.get('quotas'),
        'observations': observations,
    }
    return report, set(actual)


def history_reports(history_dir: Path, cohort: set[str]):
    if not history_dir.is_dir() or not (history_dir / 'provenance.json').is_file():
        return [], [], [], ""
    metadata = load_json(history_dir / 'provenance.json')
    if int(metadata.get('cohort_size', -1)) != len(cohort):
        raise ValueError('Историческая обработка выполнена для другого размера когорты.')
    asked = [int(y) for y in metadata.get('reporting_years_requested', [])]
    if 2024 in asked:
        raise ValueError('2024 год нужно брать только из опорной выборки, без повторного сканирования.')
    if len(set(asked)) != len(asked) or any(y not in (2022, 2023, 2025) for y in asked):
        raise ValueError('Для объединения допустимы только 2022, 2023 и 2025 годы.')
    rows = load_csv(history_dir / 'panel.csv', ';')
    by_report = {}
    for metadata_report in metadata.get('archive_reports', []):
        yr = int(metadata_report['reporting_year'])
        snap = metadata_report['snapshot_date']
        validate_year(yr, snap)
        if yr not in asked or (yr, snap) in by_report:
            raise ValueError('Повторяющийся либо неожиданный исторический отчет.')
        source_url = metadata_report.get('source_url', '')
        if not source_url.startswith(FNS_URL):
            raise ValueError('Отсутствует официальный URL исторического архива.')
        key_file = history_dir / 'checkpoints' / f'{yr}.json'
        if not key_file.exists():
            key_file = history_dir / 'reports' / f'{yr}.json'
        if key_file.exists():
            saved_key = load_json(key_file).get('key')
            expected_key = checkpoint_key(source_url, snap, cohort)
            if saved_key != expected_key:
                raise ValueError('Контрольная точка другого набора ИНН или источника.')
        else:
            raise ValueError('Не найдена контрольная точка или завершенный отчет для подтверждения когорты.')
        by_report[(yr, snap)] = {**metadata_report, 'observations': []}
    for r in rows:
        yr = int(r['employee_year'])
        snap = r['snapshot_date']
        if r['inn'] not in cohort:
            raise ValueError('В исторической панели найден ИНН вне опорной когорты.')
        if (yr, snap) not in by_report:
            raise ValueError('Наблюдение не имеет соответствующего отчета архива.')
        if int(r['employee_count']) < 0:
            raise ValueError('Отрицательная численность в исторической панели.')
        by_report[(yr, snap)]['observations'].append({**r, 'employee_year': yr,
                                                       'employee_count': int(r['employee_count']),
                                                       'features_verified_prior': False})
    return list(by_report.values()), asked, metadata.get('archive_errors', []), metadata.get('note', '')


def main(argv=None):
    parser = argparse.ArgumentParser(description='Объединение опорной группы ФНС 2024 с историческими архивами')
    parser.add_argument('--anchor', type=Path, default=Path('data/fns_anchor_2024'))
    parser.add_argument('--history', type=Path, default=Path('data/fns_history_anchor_2024'))
    parser.add_argument('--output', type=Path, default=Path('data/fns_panel_anchor_2024'))
    args = parser.parse_args(argv)
    if args.output.resolve() in (args.anchor.resolve(), args.history.resolve()):
        parser.error('Каталог результатов должен отличаться от исходных каталогов.')
    anchor, cohort = anchor_report(args.anchor)
    historical, asked, errors, history_note = history_reports(args.history, cohort)
    if not historical:
        print('ВНИМАНИЕ: исторические архивы еще не обработаны; будет сохранен только 2024 год.')
    reports = sorted([anchor, *historical], key=lambda r: int(r['reporting_year']))
    panel = merge_cohort_reports(reports)
    args.output.mkdir(parents=True, exist_ok=True)
    with (args.output / 'panel.csv').open('w', encoding='utf-8-sig', newline='') as file:
        writer = csv.DictWriter(file, fieldnames=PANEL_COLUMNS, extrasaction='ignore', delimiter=';')
        writer.writeheader()
        writer.writerows(panel['observations'])
    metadata = {
        'reporting_years_requested': sorted(set([2024, *asked])),
        'cohort_size': len(cohort),
        'archive_errors': errors,
        'archive_reports': [{k: v for k, v in report.items() if k != 'observations'} for report in reports],
        'panel_summary': {k: v for k, v in panel.items() if k != 'observations'},
        'training_approved': False,
        'note': 'Исследовательская панель. Опорная когорта отобрана по положительной численности в 2024 году; '
                'не является репрезентативной случайной выборкой. '
                'Присутствие ИНН в опорном году не подтверждает наличие в других годах. '
                'Требуется независимый аудит доступности признаков и происхождения данных. ' + history_note,
    }
    (args.output / 'provenance.json').write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding='utf-8')
    print('Сохранена панель:', args.output / 'panel.csv')
    print('Наблюдений:', len(panel['observations']))
    print('Уникальных работодателей:', panel['distinct_inns'])
    print('Отчетных лет:', panel['distinct_reporting_years'])
    print('Работодателей с 3+ годами:', panel['inns_with_three_or_more_years'])
    print('Полные для выбранной когорты публикации:', panel['complete_publications'], 'из', panel['publications'])
    print('Обучение не разрешено до проверки полноты и временного аудита.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
