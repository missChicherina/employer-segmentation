#!/usr/bin/env python3
"""Reproducibly derive a coherent integration-test package from two 2024 FNS anchors.

The 2024 employee_count/region_code/okved_code are sampled from the provided
FNS-derived records. Employer identifiers/names, other years, external income,
registrations and CRM outcomes are generated for integration testing.
"""
from __future__ import annotations
import csv
import hashlib
import io
import json
import math
import random
import shutil
import sys
import zipfile
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

SEED = 20261207
RNG = random.Random(SEED)
SRC = Path(sys.argv[1]) if len(sys.argv)>1 else Path('DATA03_FNS_sources.zip')
OUT = Path(sys.argv[2]) if len(sys.argv)>2 else Path('DATA03_VKR_integrated')
if not SRC.is_file():
    raise SystemExit(f'Не найден исходный ZIP: {SRC}. Передай его первым аргументом.')
DATA = OUT / 'data'
NEG = OUT / 'negative_tests'
SCRIPTS = OUT / 'scripts'
REPORTS = OUT / 'reports'
for p in (DATA, NEG, SCRIPTS, REPORTS): p.mkdir(parents=True, exist_ok=True)

IM_FIELDS = ['inn','name','sme_category','employee_count','employee_year','okved_code','region_code']
ENR_FIELDS = ['inn','registration_date','annual_income','income_year']
CRM_FIELDS = ['inn','scenario','contact_date','status','result_date','document_ref']


def write_csv(path, fields, rows, sep=','):
    with open(path,'w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f, fieldnames=fields, delimiter=sep, extrasaction='ignore', lineterminator='\n')
        w.writeheader(); w.writerows(rows)
    return len(rows)


def valid_inn(inn):
    if len(inn)!=10 or not inn.isascii() or not inn.isdigit():return False
    return sum(int(d)*w for d,w in zip(inn[:9],[2,4,10,3,5,9,4,6,8]))%11%10==int(inn[-1])


def pseudo_inn(i):
    first9='9908'+f'{i:05d}'
    return first9+str(sum(int(d)*w for d,w in zip(first9,[2,4,10,3,5,9,4,6,8]))%11%10)


def band(c):
    if c is None:return 'MISSING_DATA'
    if c==0:return 'NO_EMPLOYEES'
    return 'S1' if c<=15 else ('S2' if c<=50 else 'S3')

# Zip contains TWO members with the SAME name; address by ZipInfo, not a string.
raw_all=[]
source_info=[]
with zipfile.ZipFile(SRC) as z:
    for index, info in enumerate(z.infolist()):
        raw=z.read(info)
        rows=list(csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))))
        assert len(rows)==1000, (index,len(rows))
        source_info.append({'zip_member_index':index,'zip_member_name':info.filename,
                            'sha256':hashlib.sha256(raw).hexdigest(),'rows':len(rows)})
        raw_all.extend(rows)
assert len(raw_all)==2000
assert len({r['inn'] for r in raw_all})==2000
assert all(valid_inn(r['inn']) and r['employee_year']=='2024' and r['employee_count'].isdigit() for r in raw_all)
assert all(r['region_code'] and r['okved_code'] for r in raw_all)
by_band=defaultdict(list)
for r in raw_all:
    by_band[band(int(r['employee_count']))].append(r)
TARGET={'S1':350,'S2':400,'S3':250}
assert all(len(by_band[k]) >= n for k,n in TARGET.items())

def selected_from(group,k):
    rows=by_band[group][:]
    RNG.shuffle(rows)
    def p(r):
        c=int(r['employee_count'])
        if group=='S1':return 0 if 11<=c<=15 else 1
        if group=='S2':return 0 if (16<=c<=21 or 45<=c<=50) else 1
        return 0 if 51<=c<=60 else 1
    rows.sort(key=p)
    return rows[:k]

selected=[]
for name,n in TARGET.items():selected.extend(selected_from(name,n))
RNG.shuffle(selected)
assert len(selected)==1000 and len({r['inn'] for r in selected})==1000

WORDS=['МЕРИДИАН','ГРАНИТ','ВЕКТОР','ГОРИЗОНТ','АЛЬТАИР','СЕВЕР','ПАРИТЕТ','ОРБИТА','СПЕКТР','ТРАЕКТОРИЯ','ФОРУМ','КВАРЦ','ЛИНИЯ','РИТМ','МАГИСТРАЛЬ','ПРОГРЕСС','БЕРЕГ','АКЦЕНТ','ИМПУЛЬС','КОНТУР']
profiles=[]
for i,r in enumerate(selected,1):
    count=int(r['employee_count'])
    profiles.append({'number':i, 'inn':pseudo_inn(i),
       'name':f'ООО "{WORDS[(i*7)%len(WORDS)]} {i:04d}"',
       'sme_category':r['sme_category'], 'region_code':r['region_code'],
       'okved_code':r['okved_code'], 'anchor_count_2024':count,
       'source_inn_sha256':hashlib.sha256(r['inn'].encode()).hexdigest()})
assert all(valid_inn(r['inn']) for r in profiles)
assert not {r['inn'] for r in profiles}.intersection({r['inn'] for r in raw_all})

# 2023, 2025 trajectories anchored on observed FNS-derived 2024 counts.
counts={}
for p in profiles:
    base=p['anchor_count_2024']
    s=max(2, int(round(base*0.06)))
    counts[p['inn']]={2024:base, 2023:max(1,base+RNG.randint(-s,s)),2025:max(1,base+RNG.randint(-s,s))}

# Pre-specified boundary transitions, independent of any future bank labels.
def override_trajectory(year, origin, lo, hi, new_lo, new_hi, max_changes):
    candidates=[p for p in profiles if band(p['anchor_count_2024'])==origin and lo<=p['anchor_count_2024']<=hi]
    RNG.shuffle(candidates)
    for p in candidates[:max_changes]:
        counts[p['inn']][year]=RNG.randint(new_lo,new_hi)
    return len(candidates[:max_changes])

overrides={}
# 2023->2024: S2->S1, S1->S2, S3->S2, S2->S3
# 2024->2025: S1->S2, S2->S1, S2->S3, S3->S2
for year in (2023,2025):
    overrides[f'{year}_S1_to_S2'] = override_trajectory(year,'S1',12,15,16,19,18)
    overrides[f'{year}_S2_to_S1'] = override_trajectory(year,'S2',16,21,11,15,22)
    overrides[f'{year}_S2_to_S3'] = override_trajectory(year,'S2',45,50,51,55,18)
    overrides[f'{year}_S3_to_S2'] = override_trajectory(year,'S3',51,60,45,50,18)

# Explicit missing-data/zero-headcount cases in historical comparators.
edge_ids=list(range(50,90))
RNG.shuffle(edge_ids)
for j in edge_ids[:6]:counts[profiles[j]['inn']][2023]=0
for j in edge_ids[6:12]:counts[profiles[j]['inn']][2023]=None
for j in edge_ids[12:18]:counts[profiles[j]['inn']][2025]=0
for j in edge_ids[18:24]:counts[profiles[j]['inn']][2025]=None

headcounts={}
for year in (2023,2024,2025):
    out=[]
    for p in profiles:
        c=counts[p['inn']][year]
        out.append({'inn':p['inn'],'name':p['name'],'sme_category':p['sme_category'],
                    'employee_count':'' if c is None else c,
                    'employee_year':'' if c is None else year,
                    'okved_code':p['okved_code'],'region_code':p['region_code']})
    path=DATA/f'{year}_employers.csv'
    write_csv(path,IM_FIELDS,out)
    headcounts[year]=dict(Counter(band(counts[p['inn']][year]) for p in profiles))

# Registration dates and time-aligned income documents. These are generated fields.
registration={}
incomes={}
for p in profiles:
    year=RNG.randint(1997,2021)
    registration[p['inn']]=date(year,RNG.randint(1,12),RNG.randint(1,28)).isoformat()
    avg=max(0,p['anchor_count_2024'])
    # Income is used as a simulation feature; values span small and mid-size firms.
    incomes[p['inn']] = round((350_000 + 900_000 * avg + 2_500_000*(avg>40))*RNG.uniform(0.65,1.35),2)
for anchor_year, income_year in ((2024,2024),(2025,2025)):
    rows=[]
    for p in profiles:
        amount=incomes[p['inn']]*(1 if anchor_year==2024 else RNG.uniform(0.93,1.18))
        rows.append({'inn':p['inn'],'registration_date':registration[p['inn']],
                     'annual_income':f'{amount:.2f}','income_year':income_year})
    write_csv(DATA/f'{anchor_year}_enrichment.csv',ENR_FIELDS,rows)

# 1000 modelable CRM events for the 2025 snapshot published 2026-08-10.
# Contact dates in 2026-09/10/11, all results precede today (2026-12-07).
crm=[]
for i,p in enumerate(profiles):
    scen='B2B' if i < 500 else 'PAYROLL'
    # Last month is independent chronological holdout, never reused in train.
    within=i if i<500 else i-500
    month=9 if within < 170 else (10 if within < 340 else 11)
    day=10+((i*3)%11)
    contact=date(2026,month,day)
    c=counts[p['inn']][2025] or 0
    group=p['okved_code'][:2]
    region=p['region_code']
    score=(-0.4+0.006*min(c,300) +
           (0.50 if group in ('46','47','62','68','49','52') else -0.10) +
           (0.40 if region in ('77','78','50','66') else 0.0))
    if scen=='PAYROLL':
        score+= (0.48 if 16<=c<=120 else -0.13) -0.08
    else:
        score+= (0.45 if c>=30 else 0.0) -0.16
    p_win=1/(1+math.exp(-max(-5,min(5,score))))
    status='WON' if RNG.random()<p_win else 'LOST'
    if within%13==0: status='CONTACTED'
    result=contact+timedelta(days=(1+(i%6))) if status!='CONTACTED' else None
    assert result is None or result<=date(2026,12,7)
    crm.append({'inn':p['inn'],'scenario':scen,'contact_date':contact.isoformat(),
                'status':status,'result_date':result.isoformat() if result else '',
                'document_ref':f'DATA03_{scen}_{p["number"]:05d}'})
write_csv(DATA/'2025_crm_B2B_PAYROLL.csv',CRM_FIELDS,crm,sep=';')

# Valid edge data in its own batch. Includes zero/missing/borderlines/outliers.
edge_specs=[0,None,1,2,14,15,16,17,49,50,51,52,299,500,700,1200,3,5,6,10,12,20,30,40,60,85,110,150,180,250]
edge=[]
for j,c in enumerate(edge_specs, start=1001):
    edge.append({'inn':pseudo_inn(j),'name':f'ООО "КОНТРОЛЬНАЯ ГРУППА {j}"',
        'sme_category': 'MICRO' if c is None or c<=15 else ('SMALL' if c<=100 else 'MEDIUM'),
        'employee_count': '' if c is None else c,
        'employee_year': '' if c is None else 2025,
        'okved_code': '' if j in (1017,1021) else '62.01',
        'region_code': '' if j in (1020,1022) else '77'})
write_csv(DATA/'2025_boundary_quality_cases.csv',IM_FIELDS,edge)

# Manual CRUD examples must operate ONLY after importing edge batch, never in the CRM batch.
manual = '''# UI-20. Проверка регистрации и завершения B2B и PAYROLL

Сначала импортируй `data/2025_boundary_quality_cases.csv` с датой среза `2026-08-10` и запомни номер созданной загрузки. Используй эту загрузку только для ручных проверок, чтобы не создавать дубликаты в основной CRM-выборке.

Сценарий 1. Создать обращение B2B по ИНН `{inn1}`. Дата обращения `2026-12-01`, статус `CONTACTED`, дата результата пустая, документ `DATA03_UI20_B2B_CONTACT_01`. Сохранить, открыть журнал, запомнить идентификатор. В форме завершения выбрать `WON`, дату результата `2026-12-02`, документ `DATA03_UI20_B2B_WON_01`. После обновления журнала проверить результат и запрет повторного завершения.

Сценарий 2. Создать обращение B2B по ИНН `{inn2}`. Дата обращения `2026-12-02`, статус `CONTACTED`, документ `DATA03_UI20_B2B_CONTACT_02`. Завершить с `LOST` от `2026-12-03`, документ `DATA03_UI20_B2B_LOST_02`. Проверить отдельные счетчики WON и LOST.

Сценарий 3. Создать обращение PAYROLL по ИНН `{inn3}`. Дата обращения `2026-12-03`, статус `WON`, дата результата `2026-12-04`, документ `DATA03_UI20_PAYROLL_WON_01`. Проверить отдельный счетчик PAYROLL.

Отрицательные сценарии. Повторить создание события с тем же ИНН, направлением и датой; попробовать завершить уже завершенное обращение; указать дату результата раньше даты обращения; указать ИНН отсутствующей организации.

Создавать ручные обращения следует в отдельной тестовой базе. Операции сохранения меняют состояние базы и могут влиять на расчет показателей.
'''.format(inn1=edge[5]['inn'],inn2=edge[6]['inn'],inn3=edge[10]['inn'])
(OUT/'UI20_manual_test.md').write_text(manual,encoding='utf-8')

# Deliberately malformed examples for negative tests. Do not mix with valid files.
write_csv(NEG/'01_duplicate_inn.csv',IM_FIELDS,[edge[2],edge[2]])
bad=dict(edge[2]); bad['inn']=bad['inn'][:9]+str((int(bad['inn'][-1])+1)%10)
write_csv(NEG/'02_invalid_inn_checksum.csv',IM_FIELDS,[bad])
bad=dict(edge[2]);bad['employee_year']='2027'
write_csv(NEG/'03_future_employee_year.csv',IM_FIELDS,[bad])
bad=dict(edge[2]);bad['employee_count']='not_a_number'
write_csv(NEG/'04_invalid_employee_count.csv',IM_FIELDS,[bad])
write_csv(NEG/'05_missing_required_column.csv', ['name','sme_category','employee_count','employee_year','okved_code','region_code'],[edge[2]])
write_csv(NEG/'06_enrichment_bad_header.csv',['company_id','registration_date','annual_income','income_year'],[{'company_id':edge[2]['inn'],'registration_date':'2021-01-01','annual_income':'200000.00','income_year':2025}])
# CSV outcome errors are correctly separated by ;
a=crm[0];b=crm[1]
write_csv(NEG/'07_crm_duplicate_event.csv',CRM_FIELDS,[a,a],sep=';')
write_csv(NEG/'08_crm_absent_inn.csv',CRM_FIELDS,[{**a,'inn':pseudo_inn(30000)}],sep=';')
write_csv(NEG/'09_crm_date_reversal.csv',CRM_FIELDS,[{**b,'contact_date':'2026-11-15','result_date':'2026-11-14','status':'WON'}],sep=';')
write_csv(NEG/'10_crm_bad_columns.csv', ['inn','scenario','contact_date','status','document_ref','result_date'],[a],sep=';')

# Per-field trace for self-auditing, not meant for import.
transition={}
for a,b in [(2023,2024),(2024,2025)]:
    counter=Counter((band(counts[p['inn']][a]),band(counts[p['inn']][b])) for p in profiles)
    transition[f'{a}_{b}']={f'{x}_to_{y}':v for (x,y),v in sorted(counter.items())}

crm_stats=defaultdict(Counter)
for r in crm:
    crm_stats[r['scenario']]['rows']+=1
    crm_stats[r['scenario']][r['status']]+=1
    crm_stats[r['scenario']][r['contact_date'][:7]]+=1
metadata={
 'dataset_code':'DATA03','generator_version':'1.0','seed':SEED,
 'basis':'2024 FNS anchor distributions and individual 2024 headcounts; pseudonymized generated identities',
 'origin_details':('Only employee_count in reporting year 2024, region_code, okved_code and SME category '
                   'were sampled from the two supplied FNS anchor files. INNs and names are generated. '
                   '2023 and 2025 values, registration dates, income and all CRM outcomes are simulated. '
                   'This package is not evidence of actual bank contacts or FNS publications in those years.'),
 'input_sources':source_info,
 'source_input_sha256':hashlib.sha256(SRC.read_bytes()).hexdigest(),
 'cohort_size':1000,'cohort_2024_segments':TARGET,
 'source_snapshots_for_testing':{'2023':'2024-08-10','2024':'2025-08-10','2025':'2026-08-10'},
 'headcount_bands_by_year':headcounts,
 'preplanned_near_threshold_adjustments':overrides,
 'transitions':transition,
 'crm_statistics':{k:dict(v) for k,v in crm_stats.items()},
 'crm_outcome_import_mode':'is_demo=true; tests and training from this package only in isolated verification path',
 'source_enrichment_dates':{'2024':'2025-07-15','2025':'2026-07-15'},
 'requirements':{'employer_import_limit_rows':5000,'crm_import_limit_rows':1000,'enrichment_import_limit_rows':5000},
}
manifest=REPORTS/'manifest.json'
manifest.write_text(json.dumps(metadata,ensure_ascii=False,indent=2,sort_keys=True),encoding='utf-8')

# Quick intro and limitations. Clear but no repetitive UI warnings.
readme=f'''# DATA-03. Комплект данных для сквозной приемки ВКР

В комплекте 1000 согласованных организаций на три отчетных года, расширенные признаки, история B2B и зарплатных обращений, пограничные случаи и CSV с заведомыми ошибками.

## Форматы и последовательность

1. Загрузить `data/2023_employers.csv` в раздел импорта работодателей с датой среза **2024-08-10**. Записать новый номер загрузки.
2. Загрузить `data/2024_employers.csv` с датой **2025-08-10**.
3. Загрузить `data/2025_employers.csv` с датой **2026-08-10**. Это основная загрузка для банковских сценариев. Все три файла содержат одинаковые ИНН.
4. Выполнить сегментацию RULES и K-means на третьей загрузке. Проверить распределение S1/S2/S3, нулевую численность и пропуски.
5. В разделе сопоставления двух загрузок сравнить сначала 2023 с 2024, затем 2024 с 2025. Для истории конкретного работодателя взять первый ИНН из любого CSV.
6. Для классификатора численности запустить обучение на `2025_employers.csv`. Количество организаций каждого класса превышает минимальный порог.
7. Для расширенных признаков на загрузке за 2024 год импортировать `data/2024_enrichment.csv` как **OTHER_DOCUMENTED** с датой документа **2025-07-15**; на загрузке за 2025 год отдельно импортировать `data/2025_enrichment.csv` с датой **2026-07-15**. Проверить предварительное сопоставление до сохранения.
8. Для CRM-функций на загрузке за 2025 год подготовлен `data/2025_crm_B2B_PAYROLL.csv`. Раздел пакетного импорта требует точного заголовка и разделителя `;`. Сначала выполнить dry run, затем импорт в **режиме демонстрационных данных**. Сценарий ручного сохранения и завершения обращений отдельно изложен в `UI20_manual_test.md`.
9. Пограничные случаи сегментации и проверки качества находятся в `data/2025_boundary_quality_cases.csv`. Импортировать их отдельной загрузкой с датой **2026-08-10**.
10. Для отрицательных проверок по одному загружать файлы из `negative_tests`. Они специально составлены так, чтобы проверка вернула отказ и не сохранила записи.

## Что можно проверить непосредственно

Файлы работодателей содержат необходимые поля импортера, количество строк 1000 в каждом файле. Срезы позволяют проверить поиск ИНН, изменение численности, матрицу переходов, сегментацию, кластеризацию, аномалии и классификацию численности. CSV дополнительных сведений соответствует схеме `inn,registration_date,annual_income,income_year`.

CSV банковских исходов содержит 1000 строк, которые разделены между B2B и PAYROLL. Даты обращений относятся к сентябрю, октябрю и ноябрю 2026 года, даты результата не предшествуют обращению. Признаки доступны в загрузке с датой 2026-08-10. Это позволяет проверить пакетный импорт, журнал и разделение по месяцам.

**Ограничение текущего приложения.** Исходы, ввезенные с `is_demo=true`, исключаются из рабочих ML-маршрутов. Поэтому файлы сами по себе не активируют заблокированную кнопку прогноза B2B/PAYROLL. Для полноценной приемки этого функционала понадобится отдельный адаптер расчета на предоставленных данных, без отключения контроля происхождения. Пример настоящего обучения и временной проверки предусмотрен скриптом `scripts/run_data03_ml.py`.

## Происхождение данных

Основа 2024 года взята из двух приложенных наборов ФНС, при этом идентификаторы организаций заменены, чтобы искусственно созданные обращения и доходы не связывались с реальными юридическими лицами. Годы 2023 и 2025, доходы и результаты банковских предложений созданы алгоритмически. Файл `reports/manifest.json` содержит контрольные суммы исходников, фиксированное зерно генератора и распределения. Это техническая информация для методики и воспроизводимости эксперимента.

## Проверка целостности

В корне проекта выполнить ` .\\.venv\\Scripts\\python.exe .\\scripts\\verify_data03.py ` после распаковки архива с сохранением структуры каталогов. Скрипт не обращается в сеть и не меняет базу.

Для воспроизводимого сравнения B2B и PAYROLL выполнить ` .\\.venv\\Scripts\\python.exe .\\scripts\\run_data03_ml.py `. Требуется scikit-learn из окружения приложения. Результат сохранится в `reports/offline_ml_metrics.json`.
'''
(OUT/'README.md').write_text(readme,encoding='utf-8')

# Store script source for repeatability without original raw input files.
if Path(__file__).resolve() != (SCRIPTS/'build_data03.py').resolve():
    shutil.copy2(Path(__file__), SCRIPTS/'build_data03.py')
print('Created',OUT)
print('2024',TARGET,'years',headcounts)
print('transitions',transition)
print('crm',dict(crm_stats))
