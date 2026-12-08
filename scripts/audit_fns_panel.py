"""Audit a previously extracted FNS panel without networking or DB access."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
from services.fns_panel_audit import audit_panel


def main(argv=None):
    p = argparse.ArgumentParser(description='Аудит исторической панели ФНС без сети и без записи в БД')
    p.add_argument('--directory', type=Path, default=Path('data/historical_cohort'))
    args = p.parse_args(argv)
    result = audit_panel(args.directory / 'panel.csv', args.directory / 'provenance.json')
    target = args.directory / 'audit.json'
    target.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print('Отчет:', target)
    print('Годы:', ', '.join(map(str, result['requested_reporting_years'])))
    print('Работодателей:', result['unique_employers'])
    print('Примеры по опорным годам:', result['three_year_examples_by_anchor_year'])
    print('Структурная готовность:', 'да' if result['structural_readiness'] else 'нет')
    print('Обучение:', 'не разрешено без независимой проверки происхождения и времени доступности')
    for reason in result['blockers']:
        print(' -', reason)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
