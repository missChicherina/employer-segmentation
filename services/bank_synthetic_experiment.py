"""Isolated synthetic-only research demonstrations, never bank outcome predictions.

No database engine, real identifiers or CRM documents are imported. Metrics
measure recovery of a synthetic generating rule, NOT business performance.
"""
from __future__ import annotations

from datetime import date
import math

import numpy as np
from sklearn.compose import ColumnTransformer
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import balanced_accuracy_score, f1_score, confusion_matrix
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

SCENARIOS=('PAYROLL','B2B')


def generate_synthetic(scenario: str, n: int = 900) -> list[dict]:
    if scenario not in SCENARIOS:
        raise ValueError('Неизвестный демонстрационный сценарий.')
    if not 240 <= n <= 4000:
        raise ValueError('Размер учебной выборки вне допустимого диапазона.')
    rng=np.random.default_rng(410 if scenario=='PAYROLL' else 420)
    regions=('77','78','50','52','16','66')
    industries=('46','47','62','43','56','86')
    result=[]
    for i in range(n):
        m=i % 36
        year=2023+m//12
        month=m%12+1
        # 8–25 days pre-contact, so the generated features are historically available.
        contact=date(year,month,25)
        available=date(year,month,1)
        employees=int(np.clip(np.rint(rng.lognormal(mean=3.15,sigma=.93)),1,250))
        age=int(rng.integers(1,26))
        log_income=float(np.clip(np.log1p(employees)*.85 + rng.normal(2.4,.65),1,12))
        region=str(rng.choice(regions))
        industry=str(rng.choice(industries))
        # Two deliberately DIFFERENT simulation mechanisms, fully disclosed.
        if scenario=='PAYROLL':
            signal=(-2.0 + .65*math.log1p(employees) + .05*age
                    + (.40 if industry in ('46','47') else 0)
                    - (.35 if region=='66' else 0))
        else:
            signal=(-2.2 + .31*log_income + .035*age
                    + (.35 if industry in ('62','86') else 0)
                    - (.25 if region=='16' else 0))
        # Mild recorded year effect avoids perfectly stationary synthetic data.
        signal += .08*(year-2023)
        p=1/(1+math.exp(-signal))
        won=bool(rng.random() < p)
        result.append({'synthetic_id':f'DEMO-{scenario}-{i:05d}',
            'scenario':scenario,'is_synthetic':True,'contact_date':contact,
            'features_available_at':available,'employee_count':employees,
            'age_years':age,'log_income':log_income,'region_code':region,
            'okved_group':industry,'status':'WON' if won else 'LOST'})
    return result


def run_synthetic_experiment(scenario: str, n: int = 900) -> dict:
    rows=generate_synthetic(scenario,n)
    ids=[r['synthetic_id'] for r in rows]
    assert len(ids)==len(set(ids)) and all(r['features_available_at'] < r['contact_date'] for r in rows)
    cutoff=date(2025,7,1)
    train=[r for r in rows if r['contact_date'] < cutoff]
    test=[r for r in rows if r['contact_date'] >= cutoff]
    if min(len(train),len(test)) < 30:
        raise ValueError('Недостаточно учебных примеров для проверки.')
    features=('employee_count','age_years','log_income','region_code','okved_group')
    categoric=['region_code','okved_group']
    numeric=['employee_count','age_years','log_income']
    X_train=[{k:r[k] for k in features} for r in train]
    X_test=[{k:r[k] for k in features} for r in test]
    from sklearn.feature_extraction import DictVectorizer
    # Train-only preprocessing keeps test distributions out of encoding/scaling.
    from sklearn.compose import make_column_transformer
    import pandas as pd
    a=pd.DataFrame(X_train);b=pd.DataFrame(X_test)
    y_train=[int(r['status']=='WON') for r in train]
    y_test=[int(r['status']=='WON') for r in test]
    if len(set(y_train))!=2 or len(set(y_test))!=2:
        raise ValueError('Для сравнения необходимы оба исхода в обучении и проверке.')
    scores=[]
    models=[('DummyClassifier',DummyClassifier(strategy='most_frequent')),
            ('LogisticRegression',LogisticRegression(max_iter=600,random_state=42,class_weight='balanced')),
            ('RandomForest',RandomForestClassifier(n_estimators=80,max_depth=7,
                                                     min_samples_leaf=5,random_state=42,class_weight='balanced'))]
    for name,model in models:
        transform=ColumnTransformer([
            ('numeric', StandardScaler(), numeric),
            ('categoric',OneHotEncoder(handle_unknown='ignore'),categoric)],
            remainder='drop')
        pipeline=make_pipeline(transform,model)
        pipeline.fit(a,y_train)
        pred=pipeline.predict(b)
        tn,fp,fn,tp=confusion_matrix(y_test,pred,labels=[0,1]).ravel()
        scores.append({'model':name,'macro_f1':round(float(f1_score(y_test,pred,average='macro',zero_division=0)),4),
                       'balanced_accuracy':round(float(balanced_accuracy_score(y_test,pred)),4),
                       'confusion':{'true_lost':int(tn),'false_won':int(fp),'false_lost':int(fn),'true_won':int(tp)}})
    return {'scenario':scenario,'origin':'SYNTHETIC_GENERATED','synthetic_only':True,
            'production_training_approved':False,'real_bank_quality_measured':False,
            'dataset_size':len(rows),'train_count':len(train),'test_count':len(test),
            'train_period':'2023-01 .. 2025-06','test_period':'2025-07 .. 2025-12',
            'train_won':sum(y_train),'test_won':sum(y_test),'scores':scores,
            'limitations':('Исходы сгенерированы искусственным вероятностным правилом. '
                'Метрики отражают только учебный сценарий и не оценивают '
                'вероятность сделки, подключение реального работодателя или качество банковской CRM.')}
