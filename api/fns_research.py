"""Read-only local research status for the historical FNS cohort."""
from pathlib import Path
import json
from fastapi import APIRouter

router=APIRouter(prefix='/api/fns-research',tags=['fns-research'])
ROOT=Path(__file__).resolve().parents[1]/'data'/'historical_cohort'

@router.get('/summary')
def summary():
    if not (ROOT/'panel.csv').exists() or not (ROOT/'provenance.json').exists():
        return {'status':'not_collected','message':'Историческая панель еще не собрана.'}
    from services.fns_panel_audit import audit_panel
    try:
        audit=audit_panel(ROOT/'panel.csv',ROOT/'provenance.json')
    except (ValueError,OSError,KeyError,TypeError,json.JSONDecodeError) as exc:
        return {'status':'invalid','message':str(exc)}
    result={'status':'audited','audit':audit}
    exp=ROOT/'transition_experiment.json'
    if exp.exists():
        try:
            data=json.loads(exp.read_text(encoding='utf-8'))
            if data.get('status')=='retrospective_research_only':
                # Expose only aggregate metrics. No raw employer identifiers.
                result['experiment']={k:data[k] for k in ('status','train_target_years','test_target_year',
                    'train_examples','test_examples','train_class_counts','test_class_counts','models') if k in data}
        except (ValueError,OSError,KeyError,TypeError):
            result['experiment_error']='Исследовательский отчет не прочитан.'
    return result
