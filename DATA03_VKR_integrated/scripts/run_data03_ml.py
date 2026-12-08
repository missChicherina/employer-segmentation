#!/usr/bin/env python3
"""Real sklearn fit/score using DATA03 CSVs and a chronologically held-out month."""
from __future__ import annotations
import csv
import json
import math
from collections import Counter
from datetime import date
from pathlib import Path

from sklearn.dummy import DummyClassifier
from sklearn.ensemble import RandomForestClassifier
from sklearn.feature_extraction import DictVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import balanced_accuracy_score, confusion_matrix, f1_score

ROOT=Path(__file__).resolve().parent.parent
DATA=ROOT/'data'


def load(name,sep=','):
    with (DATA/name).open(encoding='utf-8-sig',newline='') as f:
        return list(csv.DictReader(f,delimiter=sep))


def features(employer,external):
    c=int(employer['employee_count']) if employer['employee_count'] else 0
    income=float(external['annual_income'])
    reg=date.fromisoformat(external['registration_date'])
    age=(date(2026,8,10)-reg).days/365.25
    return {'headcount_log':math.log1p(c),
            'annual_income_log':math.log1p(income),
            'age_years':age,
            'region='+employer['region_code']:1,
            'okved='+employer['okved_code'][:2]:1}


def fit_and_score():
    employers={r['inn']:r for r in load('2025_employers.csv')}
    enrich={r['inn']:r for r in load('2025_enrichment.csv')}
    crm=load('2025_crm_B2B_PAYROLL.csv',sep=';')
    results={'origin':'ALGORITHMICALLY_GENERATED_CASES',
             'training_type':'actual sklearn fit and chronological holdout',
             'feature_date':'2026-08-10','enrichment_date':'2026-07-15',
             'test_month':'2026-11','models':{}}
    for scenario in ('B2B','PAYROLL'):
        rows=[r for r in crm if r['scenario']==scenario and r['status'] in ('WON','LOST')]
        train=[r for r in rows if r['contact_date']<'2026-11-01']
        test=[r for r in rows if r['contact_date']>='2026-11-01']
        assert min(len(train),len(test))>=30
        assert all(r['result_date']<'2026-11-01' for r in train), 'leakage: training labels not yet known'
        assert not {r['inn'] for r in train}.intersection({r['inn'] for r in test})
        vec=DictVectorizer(sparse=True)
        xtr=vec.fit_transform([features(employers[r['inn']],enrich[r['inn']]) for r in train])
        xte=vec.transform([features(employers[r['inn']],enrich[r['inn']]) for r in test])
        ytr=[int(r['status']=='WON') for r in train]
        yte=[int(r['status']=='WON') for r in test]
        models=[('DummyClassifier',DummyClassifier(strategy='most_frequent')),
                ('LogisticRegression',LogisticRegression(max_iter=1500,random_state=42,class_weight='balanced')),
                ('RandomForest',RandomForestClassifier(n_estimators=150,max_depth=8,
                    min_samples_leaf=4,random_state=42,class_weight='balanced'))]
        scores=[]
        for name,est in models:
            est.fit(xtr,ytr)
            p=est.predict(xte)
            scores.append({'model':name,
                           'macro_f1':round(float(f1_score(yte,p,average='macro',zero_division=0)),4),
                           'balanced_accuracy':round(float(balanced_accuracy_score(yte,p)),4),
                           'confusion_matrix_labels_LOST_WON':confusion_matrix(yte,p,labels=[0,1]).tolist()})
        results['models'][scenario]={
            'train':len(train),'test':len(test),
            'train_label_counts':dict(Counter(r['status'] for r in train)),
            'test_label_counts':dict(Counter(r['status'] for r in test)),
            'algorithm_scores':scores}
        print(f'{scenario} | обучение {len(train)}, проверка {len(test)}')
        for s in scores:
            print(f'  {s["model"]}: Macro F1={s["macro_f1"]:.4f}, Balanced Accuracy={s["balanced_accuracy"]:.4f}')
    dest=ROOT/'reports/offline_ml_metrics.json'
    dest.write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
    print('Результаты:',dest)

if __name__=='__main__':fit_and_score()
