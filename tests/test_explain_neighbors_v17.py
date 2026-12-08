"""V17 ML explanation and label-free similar employer checks."""
import io
import numpy as np
import joblib
from sqlalchemy import text
from sqlalchemy.orm import Session
from sklearn.linear_model import LogisticRegression
from test_ml_showcase_v16 import showcase


def test_nearest_neighbors_excludes_self_and_uses_only_available_features(showcase):
    svc, _ = showcase
    result = svc.predict(6, [1], inn='0123456789')
    neighbors = result['similar_organizations']['neighbors']
    assert len(neighbors) == 1
    assert neighbors[0]['inn'] == '1234567890'
    assert all('similarity' in n and 'reasons' in n for n in neighbors)
    assert neighbors[0]['known_segment'] == 'S2'  # output context only, not matching feature
    assert result['predictions'][0]['explanation']['method'] == 'unavailable'
    assert result['predictions'][0]['class_probabilities'] is not None


def test_neighbors_scoring_region_and_okved_without_known_count(showcase):
    svc, _ = showcase
    with svc.engine.begin() as conn:
        conn.execute(text("INSERT INTO employer (employer_id, inn, name) VALUES (3, '1234567800', 'ООО ТЕСТ')"))
        conn.execute(text("INSERT INTO employer_observation (observation_id, employer_id, batch_id, sme_category, employee_count, okved_code, region_code) VALUES (3,3,6,'MICRO',NULL,'56.10','02')"))
    result = svc.predict(6, [1], inn='0123456789')
    assert result['similar_organizations']['neighbors'][0]['inn'] == '1234567800'
    assert result['similar_organizations']['neighbors'][0]['reasons']['same_region']
    assert result['similar_organizations']['neighbors'][0]['reasons']['same_detailed_okved']
    assert result['similar_organizations']['neighbors'][0]['known_segment'] is None


def test_linear_explanation_reconstructs_multiclass_decision_function(showcase):
    svc, _ = showcase
    from services.headcount_prediction_service import _pipeline, _features, ClassifierRun, PROTOCOL
    regions = ['02','77','01'] * 12
    codes = ['56.10','62.01','01.11'] * 12
    names = ['ПЕКАРНЯ СЕВЕР','СЕТЬ СЕРВИС','АГРО ПРОДУКТ'] * 12
    labels = ['S1','S2','S3'] * 12
    X = np.array([_features(a,b,c) for a,b,c in zip(regions,codes,names)], dtype=object)
    model = _pipeline(LogisticRegression(max_iter=700, random_state=42, class_weight='balanced'), detailed=True, name_text=True)
    model.fit(X, labels)
    features = np.array([_features('02','56.10','ПЕКАРНЯ СЕВЕР')], dtype=object)
    explanation = svc._explain_pipeline(model, features)
    assert explanation['method'] == 'linear_contributions', explanation
    assert np.isclose(explanation['linear_score'], model.decision_function(features)[0][list(model.classes_).index(model.predict(features)[0])], atol=1e-6)
    assert explanation['features']
    data = io.BytesIO();joblib.dump(model,data)
    with Session(svc.engine) as db, db.begin():
        db.add(ClassifierRun(batch_id=6, model_data=data.getvalue(),
                             parameters_json={'protocol':PROTOCOL, 'best_model':'logreg_name_text',
                                              'test_metrics':{'macro_f1':0.42,'recall_by_class':{'S1':.5,'S2':.1,'S3':.2}}}))
    response = svc.predict(6,[4],inn='0123456789')
    e = response['predictions'][0]['explanation']
    assert e['method'] == 'linear_contributions'
    assert set(response['predictions'][0]['class_probabilities']) == {'S1','S2','S3'}
    assert abs(sum(response['predictions'][0]['class_probabilities'].values())-1)<1e-5


def test_no_model_refitting_in_inference(showcase, monkeypatch):
    svc, _ = showcase
    def forbidden(*args, **kwargs):
        raise AssertionError('Inference must not call fit')
    from sklearn.dummy import DummyClassifier
    monkeypatch.setattr(DummyClassifier, 'fit', forbidden)
    # Prediction reuses the fitted estimator, while neighbor TF-IDF is unsupervised.
    result = svc.predict(6, [1], inn='0123456789')
    assert result['predictions'][0]['predicted_segment'] == 'S1'
