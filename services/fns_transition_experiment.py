"""Strict retrospective transition experiment from historical FNS panel data.

This is an offline research experiment, not an operational predictor.
Every training feature is derived from the two historical years, never from
next year's record. No synthesized outcomes. The latest label year is held out.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date
import csv
import json
from pathlib import Path

# These research segments are project-specific employee bands, not legal SME classes.
def _segment(number: int) -> str:
    if number < 0:
        raise ValueError('Отрицательная численность.')
    if number <= 15:
        return 'S1'
    if number <= 50:
        return 'S2'
    return 'S3'


def make_examples(rows: list[dict]) -> list[dict]:
    by_inn = defaultdict(dict)
    conflicts = set()
    for row in rows:
        try:
            inn = row['inn'].strip()
            year = int(row['employee_year'])
            count = int(row['employee_count'])
            snap = date.fromisoformat(row['snapshot_date'])
            if len(inn) != 10 or not inn.isdigit() or not 2016 <= year <= 2100 or count < 0:
                continue
            if year != snap.year - (1 if snap.month >= 7 else 2):
                continue
        except (ValueError, KeyError, TypeError):
            continue
        key=(inn,year)
        if key in conflicts:
            continue
        if year in by_inn[inn]:
            prev=by_inn[inn][year]
            if prev['count'] != count:
                del by_inn[inn][year]
                conflicts.add(key)
            continue
        by_inn[inn][year] = {'count':count,'snapshot':snap,
            'region':row.get('region_code') or 'unknown',
            'okved':(row.get('okved_code') or 'unknown').split('.')[0]}
    examples=[]
    for inn,observations in sorted(by_inn.items()):
        for target_year in sorted(observations):
            if target_year-1 not in observations or target_year-2 not in observations:
                continue
            a,b,c=(observations[target_year-2],observations[target_year-1],observations[target_year])
            if max(a['snapshot'],b['snapshot']) >= c['snapshot']:
                continue
            examples.append(dict(inn=inn,target_year=target_year,
                past_count=a['count'],current_count=b['count'],
                delta=b['count']-a['count'],region=b['region'],okved=b['okved'],
                current_segment=_segment(b['count']),target_segment=_segment(c['count']),
                anchor_published=b['snapshot'].isoformat(),label_published=c['snapshot'].isoformat()))
    return examples


def run_experiment(panel_file: Path, provenance_file: Path, *, min_train=30, min_test=10) -> dict:
    from services.fns_panel_audit import audit_panel
    provenance = audit_panel(panel_file, provenance_file)
    if not provenance['structural_readiness']:
        raise ValueError('Структура панели не готова: ' + '; '.join(provenance['blockers']))
    with Path(panel_file).open(encoding='utf-8-sig',newline='') as f:
        rows=list(csv.DictReader(f,delimiter=';'))
    examples=make_examples(rows)
    years=sorted({r['target_year'] for r in examples})
    if len(years)<2:
        raise ValueError('Нужны минимум два разных целевых отчетных года.')
    heldout=years[-1]
    train=[r for r in examples if r['target_year']<heldout]
    test=[r for r in examples if r['target_year']==heldout]
    if len(train)<min_train or len(test)<min_test:
        raise ValueError(f'Недостаточно наблюдений для временной проверки: {len(train)} / {len(test)}.')
    if len(set(r['target_segment'] for r in train)) < 2:
        raise ValueError('Обучающая выборка содержит менее двух различных целевых классов.')
    import pandas as pd
    from sklearn.compose import ColumnTransformer
    from sklearn.dummy import DummyClassifier
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import balanced_accuracy_score, confusion_matrix, f1_score, classification_report
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import OneHotEncoder, StandardScaler
    fields=['past_count','current_count','delta','region','okved','current_segment']
    nums=['past_count','current_count','delta']
    cats=['region','okved','current_segment']
    def matrix(records):
        return pd.DataFrame.from_records([{field:r[field] for field in fields} for r in records], columns=fields)
    def estimator(model):
        return Pipeline([('features',ColumnTransformer([
            ('numeric',StandardScaler(),nums),
            ('categories',OneHotEncoder(handle_unknown='ignore'),cats)])),('model',model)])
    ytrain=[r['target_segment'] for r in train]
    ytest=[r['target_segment'] for r in test]
    models={
        'majority_baseline':DummyClassifier(strategy='most_frequent'),
        'logistic_regression':LogisticRegression(max_iter=1000,class_weight='balanced',random_state=42),
        'random_forest':RandomForestClassifier(n_estimators=120,min_samples_leaf=3,class_weight='balanced_subsample',random_state=42,n_jobs=1),
    }
    result=[]
    for name,model in models.items():
        pipeline=estimator(model)
        pipeline.fit(matrix(train),ytrain)
        pred=pipeline.predict(matrix(test))
        result.append(dict(model=name,
            macro_f1=round(float(f1_score(ytest,pred,labels=['S1','S2','S3'],average='macro',zero_division=0)),4),
            balanced_accuracy=round(float(balanced_accuracy_score(ytest,pred)),4),
            confusion_matrix=confusion_matrix(ytest,pred,labels=['S1','S2','S3']).tolist(),
            per_class=classification_report(ytest,pred,labels=['S1','S2','S3'],output_dict=True,zero_division=0)))
    return dict(status='retrospective_research_only',production_approved=False,
        note='Ретроспективная проверка на отчетных данных ФНС. Не доказана применимость к коммерческим решениям банка.',
        train_target_years=years[:-1],test_target_year=heldout,
        train_examples=len(train),test_examples=len(test),
        train_unique_employers=len(set(r['inn'] for r in train)),
        test_unique_employers=len(set(r['inn'] for r in test)),
        train_class_counts=dict(Counter(ytrain)),test_class_counts=dict(Counter(ytest)),
        feature_names=fields,models=result,
        source_audit=provenance)
