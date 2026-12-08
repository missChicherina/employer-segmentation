"""Offline, non-destructive diagnostics for a fixed historical FNS SME cohort.

No provenance claim is inferred from CSV fields alone. Does not train models.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
import csv
import json
import re

REQUIRED = {'inn', 'employee_year', 'snapshot_date', 'employee_count'}


def audit_panel(panel_path: Path, provenance_path: Path) -> dict:
    panel_path, provenance_path = Path(panel_path), Path(provenance_path)
    with provenance_path.open('r', encoding='utf-8-sig') as f:
        metadata = json.load(f)
    reports = metadata.get('archive_reports')
    if not isinstance(reports, list):
        raise ValueError('provenance.json не содержит отчетов об архивах ФНС.')
    if not reports and not metadata.get('archive_errors'):
        raise ValueError('provenance.json не содержит отчетов об архивах ФНС.')
    requested_years = sorted(set(int(y) for y in metadata.get('reporting_years_requested', [])))
    if not requested_years or any(y < 2016 or y > 2100 for y in requested_years):
        raise ValueError('Некорректный список запрошенных отчетных лет.')
    snapshots = {}
    for r in reports:
        yr = int(r['reporting_year'])
        if yr not in requested_years:
            raise ValueError('Отчетный год архива не входит в запрос.')
        snap = date.fromisoformat(r['snapshot_date'])
        if yr != snap.year - (1 if snap.month >= 7 else 2):
            raise ValueError('Дата архива противоречит отчетному году.')
        snapshots.setdefault((yr, snap.isoformat()), r)
    by_year = defaultdict(dict)
    bad_rows = []
    duplicates = 0
    conflicts = set()
    with panel_path.open('r', encoding='utf-8-sig', newline='') as f:
        reader = csv.DictReader(f, delimiter=';')
        if not reader.fieldnames or not REQUIRED.issubset(reader.fieldnames):
            raise ValueError('panel.csv не содержит обязательных столбцов.')
        for line, row in enumerate(reader, start=2):
            try:
                inn = (row.get('inn') or '').strip()
                if re.fullmatch(r'\d{10}', inn) is None:
                    raise ValueError('ИНН')
                yr = int(row['employee_year'])
                snap = date.fromisoformat(row['snapshot_date'])
                count = int(row['employee_count'])
                if count < 0 or yr not in requested_years:
                    raise ValueError('численность или год')
                if (yr, snap.isoformat()) not in snapshots:
                    raise ValueError('срез отсутствует в журнале источников')
            except (ValueError, TypeError, KeyError) as exc:
                bad_rows.append({'line': line, 'error': str(exc)})
                continue
            old = by_year[yr].get(inn)
            if old is not None:
                duplicates += 1
                if old != count:
                    conflicts.add((inn, yr))
            else:
                by_year[yr][inn] = count
    for inn, yr in conflicts:
        by_year[yr].pop(inn, None)
    all_inns = set().union(*(set(v) for v in by_year.values()))
    coverage = {str(y): len(by_year[y]) for y in requested_years}
    missing_years = [y for y in requested_years if not any(r['reporting_year'] == y for r in reports)]
    incomplete = [dict(year=int(r['reporting_year']), snapshot=r['snapshot_date'],
                       found=int(r.get('found', 0)), requested=int(r.get('requested', 0)))
                  for r in reports if r.get('complete_scan') is not True]
    consecutive = Counter()
    for inn in all_inns:
        years = sorted(y for y in requested_years if inn in by_year[y])
        for i in range(len(years) - 2):
            if years[i + 1] == years[i] + 1 and years[i + 2] == years[i] + 2:
                consecutive[years[i + 1]] += 1
    anchor_years = sorted(consecutive)
    train_count = sum(consecutive[y] for y in anchor_years[:-1])
    test_count = consecutive[anchor_years[-1]] if anchor_years else 0
    blockers = []
    if missing_years:
        blockers.append('Отсутствуют архивные отчеты за запрошенные годы.')
    if metadata.get('archive_errors'):
        blockers.append('Сетевой доступ к части архивов прервался. Возобновите поиск по контрольной точке.')
    if incomplete:
        blockers.append('Есть неполные сканирования: отсутствие ИНН в них не доказано.')
    if bad_rows:
        blockers.append('В панели найдены строки с ошибочными или неподтвержденными значениями.')
    if conflicts:
        blockers.append('Есть противоречивые записи ИНН/год.')
    if len(anchor_years) < 2:
        blockers.append('Недостаточно двух разных целевых лет для временного разделения.')
    if train_count < 30 or test_count < 10:
        blockers.append('Недостаточно наблюдений для исследовательского временного разделения (30/10).')
    blockers.append('Этот офлайн-аудит не удостоверяет историческую доступность признаков и не разрешает обучение.')
    return {
        'requested_reporting_years': requested_years,
        'archive_report_years': sorted({int(r['reporting_year']) for r in reports}),
        'missing_archive_years': missing_years,
        'archive_errors': metadata.get('archive_errors', []),
        'incomplete_archive_scans': incomplete,
        'unique_employers': len(all_inns),
        'employers_by_year': coverage,
        'three_year_examples_by_anchor_year': {str(y): consecutive[y] for y in anchor_years},
        'candidate_train_examples': train_count,
        'candidate_test_examples': test_count,
        'duplicate_rows': duplicates,
        'conflicting_employer_years': len(conflicts),
        'invalid_rows_count': len(bad_rows),
        'invalid_rows_first_ten': bad_rows[:10],
        'structural_readiness': not any([missing_years, incomplete, bad_rows, conflicts, metadata.get('archive_errors')])
            and len(anchor_years) >= 2 and train_count >= 30 and test_count >= 10,
        'model_training_approved': False,
        'blockers': blockers,
        'interpretation': 'Проверка структуры исследовательской панели. Метрики качества и прогнозы здесь не вычисляются.'
    }
