"""Run an offline research-only temporally held-out FNS segment transition study."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
from services.fns_transition_experiment import run_experiment


def main(argv=None):
    p=argparse.ArgumentParser(description='Ретроспективное обучение переходов S1/S2/S3 на реальной панели ФНС')
    p.add_argument('--directory',type=Path,default=Path('data/historical_cohort'))
    args=p.parse_args(argv)
    try:
        result=run_experiment(args.directory/'panel.csv',args.directory/'provenance.json')
    except (ValueError,FileNotFoundError) as exc:
        print('Эксперимент не запущен:',exc)
        return 2
    out=args.directory/'transition_experiment.json'
    out.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print('Сохранен исследовательский отчет:',out)
    for model in result['models']:
        print(model['model'], 'Macro F1',model['macro_f1'],'Balanced Accuracy',model['balanced_accuracy'])
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
