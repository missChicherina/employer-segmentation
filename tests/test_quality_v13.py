"""V13 feature engineering: CV-only model selection and backward compatibility."""
import csv
import io
from pathlib import Path
import joblib
import numpy as np
from sklearn.metrics import f1_score
from test_headcount_prediction_v12 import svc

CSV = Path(__file__).parents[1] / 'data/fns/fns_extended_2026_11_10.csv'


def _records():
    with CSV.open(encoding='utf-8-sig', newline='') as f:
        return [(i + 1, int(r['employee_count']) if r['employee_count'] else None,
                 r['region_code'], r['okved_code'], r['name'])
                for i, r in enumerate(csv.DictReader(f))]


def test_extended_real_fns_cv_and_test(svc):
    metadata, blob = svc.evaluate_records(_records())
    assert metadata['split']['train'] == 602
    assert metadata['split']['test'] == 151
    assert len(metadata['cv_candidates']) == 7
    assert {'logreg_name_text_undersample', 'logreg_name_text_c03'} <= {v['model'] for v in metadata['cv_candidates']}
    assert metadata['best_model'] == max(metadata['cv_candidates'],
                                        key=lambda x: x['cv_macro_f1_mean'])['model']
    assert 'organization_name_text' in metadata['features']
    assert 'sme_category' in metadata['excluded_features']
    assert 'employee_count' in metadata['excluded_features']
    assert len(metadata['test_metrics']['confusion_matrix']) == 3
    assert isinstance(joblib.load(io.BytesIO(blob)).predict(
        np.asarray([svc._features('02', '56.10', 'ПЕКАРНЯ РОМАН')], dtype=object))[0], str)


def test_feature_detail_and_missing_name(svc):
    value = svc._features('02', '56.10.1', 'ООО Пекарня Роман')
    assert value[:3] == ['02', '56', '56.10']
    assert 'ПЕКАРНЯ' in value[3]
    assert svc._features(None, None, None)[3] == 'НЕ_УКАЗАН'


def test_legacy_feature_input_supported(svc):
    metadata, payload = svc.evaluate_records([(i, 1 if i < 100 else 16 if i < 130 else 51,
                                                '02', '56.10') for i in range(1, 141)])
    assert len(metadata['cv_candidates']) == 3
    assert len(metadata['features']) == 2
    model = joblib.load(io.BytesIO(payload))
    assert model.predict(np.asarray([svc._features('02', '56.10', '')], dtype=object)).size == 1


def test_predict_api_name_optional():
    from api.headcount_prediction import EmployerFeatures
    assert EmployerFeatures(region_code='02', okved_code='56.10').name is None
    assert EmployerFeatures(region_code='02', okved_code='56.10', name='Кафе').name == 'Кафе'
