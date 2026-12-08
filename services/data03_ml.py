"""Read-only reproducible experiments on the supplied DATA-03 fixture.
Never writes outcomes or promotes generated observations to verified sources.
"""
from pathlib import Path
import csv
import math
from datetime import date
from collections import Counter
from sklearn.feature_extraction import DictVectorizer
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.dummy import DummyClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import f1_score, balanced_accuracy_score, confusion_matrix, recall_score

ROOT = Path(__file__).resolve().parents[1] / 'DATA03_VKR_integrated' / 'data'
ORIGIN = 'DATA03_ALGORITHMICALLY_GENERATED'

def read(name, delimiter=','):
    with (ROOT / name).open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f, delimiter=delimiter))

def indexed(name):
    rows = read(name)
    result = {r['inn']: r for r in rows}
    if len(result) != len(rows):
        raise ValueError('Повторяющиеся ИНН в наборе.')
    return result

def segment(row):
    n = int(row['employee_count'] or 0)
    return None if n <= 0 else 'S1' if n <= 15 else 'S2' if n <= 50 else 'S3'

def features(row, extra=None):
    n = row['employee_count']
    result = {'headcount_log': math.log1p(int(n or 0)), 'headcount_missing': int(not n),
              'region='+row['region_code']: 1, 'okved='+row['okved_code'][:2]: 1}
    if extra:
        reg = date.fromisoformat(extra['registration_date'])
        available = date(2026, 8, 10)
        if reg > available or int(extra['income_year']) > 2025:
            raise ValueError('Дополнительные признаки выходят за границу периода.')
        result.update(age_years=(available-reg).days/365.25, income_log=math.log1p(float(extra['annual_income'])))
    return result

def evaluate(train, test, labels, query, persistence=False, fitted_models=None):
    if min(len(train), len(test)) < 30 or set(y for _,y,_ in train) != set(labels) or set(y for _,y,_ in test) != set(labels):
        raise ValueError('Недостаточно наблюдений или классов для временной проверки.')
    xtr,ytr,_=zip(*train); xte,yte,old=zip(*test)
    models = [('DummyClassifier', DummyClassifier(strategy='most_frequent')),
              ('LogisticRegression', LogisticRegression(max_iter=1500, random_state=42, class_weight='balanced')),
              ('RandomForest', RandomForestClassifier(n_estimators=100,max_depth=8,min_samples_leaf=4,random_state=42,class_weight='balanced'))]
    scores=[]; forecasts=[]
    def score(name,p):
        row={'model':name,'macro_f1':float(f1_score(yte,p,labels=labels,average='macro',zero_division=0)),
             'balanced_accuracy':float(balanced_accuracy_score(yte,p)), 'confusion_matrix':confusion_matrix(yte,p,labels=labels).tolist(),
             'recall':dict(zip(labels,recall_score(yte,p,labels=labels,average=None,zero_division=0).tolist()))}
        if persistence:
            changed=[i for i,(a,b) in enumerate(zip(old,yte)) if a!=b]
            row['changed_count']=len(changed)
            row['changed_recall']=sum(p[i]==yte[i] for i in changed)/len(changed) if changed else None
        scores.append(row)
    if persistence:
        score('Сохранение сегмента',old)
    for name,model in models:
        pipe=make_pipeline(DictVectorizer(),StandardScaler(with_mean=False),model)
        pipe.fit(list(xtr),list(ytr)); score(name,pipe.predict(list(xte)))
        if fitted_models is not None: fitted_models[name]=pipe
        if query is not None:
            forecasts.append({'model':name,'prediction':str(pipe.predict([query])[0])})
    return {'origin':ORIGIN,'production_approved':False,'train_count':len(train),'test_count':len(test),
            'labels':labels,'train_classes':dict(Counter(ytr)),'test_classes':dict(Counter(yte)), 'scores':scores,'predictions':forecasts, 'random_state':42, 'protocol':'data03_temporal_v1'}

def run(scenario, inn=None, *, datasets=None, crm_rows=None, enrichment_rows=None, fitted_models=None):
    if scenario not in ('B2B','PAYROLL','TRANSITIONS'):
        raise ValueError('Неизвестный сценарий.')
    current=datasets[2025] if datasets is not None else indexed('2025_employers.csv')
    if inn is not None and inn not in current:
        raise ValueError('ИНН отсутствует в DATA-03.')
    if scenario=='TRANSITIONS':
        a=datasets[2023] if datasets is not None else indexed('2023_employers.csv')
        b=datasets[2024] if datasets is not None else indexed('2024_employers.csv')
        def pairs(x,y,year):
            rows=[]
            for k in sorted(x.keys() & y.keys()):
                s,t=segment(x[k]),segment(y[k])
                if s and t:
                    if int(x[k]['employee_year'])!=year or int(y[k]['employee_year'])!=year+1:
                        raise ValueError('Несогласованный отчетный год.')
                    rows.append((features(x[k]),t,s))
            return rows
        if inn and not segment(current[inn]):
            raise ValueError('Нет положительной численности за 2025 год для прогноза следующего периода.')
        result=evaluate(pairs(a,b,2023),pairs(b,current,2024),['S1','S2','S3'],features(current[inn]) if inn else None,True,fitted_models=fitted_models)
        result.update(train_period='2023 → 2024',test_period='2024 → 2025',prediction_period='2025 → 2026 (оценка следующего периода)',
                      limitations='Повторные ИНН допустимы для временного прогноза той же когорты; оценка не внешняя. Целевая численность не входит в признаки.')
        return result
    enrichment=enrichment_rows if enrichment_rows is not None else indexed('2025_enrichment.csv')
    rows=[r for r in (crm_rows if crm_rows is not None else read('2025_crm_B2B_PAYROLL.csv',';')) if r['scenario']==scenario and r['status'] in ('WON','LOST')]
    train=[]; test=[]; seen=set(); cutoff=date(2026,11,1)
    for r in sorted(rows,key=lambda row:(row['contact_date'],row['inn'])):
        k=r['inn']; contact=date.fromisoformat(r['contact_date']); outcome=date.fromisoformat(r['result_date'])
        if k in seen or contact <= date(2026,8,10) or outcome < contact:
            raise ValueError('Нарушена целостность или хронология обращений.')
        seen.add(k)
        if contact < cutoff and outcome >= cutoff:
            continue
        (train if contact < cutoff else test).append((features(current[k],enrichment[k]),r['status'],None))
    result=evaluate(train,test,['LOST','WON'],features(current[inn],enrichment[inn]) if inn else None,fitted_models=fitted_models)
    result.update(train_period='До 01.11.2026',test_period='Ноябрь 2026', prediction_period='Срез 10.08.2026',
                  limitations='Расчет на DATA-03. Метрики и прогнозы не подтверждают результат реальной банковской сделки.')
    return result
