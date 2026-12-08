#!/usr/bin/env python3
"""Pure-stdlib validation for DATA-03 import CSVs; no DB writes/network calls."""
from __future__ import annotations
import csv
import json
from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent
DATA=ROOT/'data'


def load(name,delimiter=','):
    with (DATA/name).open(encoding='utf-8-sig',newline='') as f:
        return list(csv.DictReader(f,delimiter=delimiter))


def valid_inn(inn):
    return (len(inn)==10 and inn.isascii() and inn.isdigit() and
        sum(int(x)*k for x,k in zip(inn[:9],[2,4,10,3,5,9,4,6,8]))%11%10==int(inn[-1]))


def band(value):
    if value=='':return 'MISSING_DATA'
    n=int(value)
    if n==0:return 'NO_EMPLOYEES'
    return 'S1' if n<=15 else ('S2' if n<=50 else 'S3')


def verify():
    years={year:load(f'{year}_employers.csv') for year in (2023,2024,2025)}
    fields=['inn','name','sme_category','employee_count','employee_year','okved_code','region_code']
    baseline={row['inn']:row for row in years[2024]}
    assert len(baseline)==1000
    for year,rows in years.items():
        assert len(rows)==1000 and set(rows[0])==set(fields),(year,'schema')
        assert {r['inn'] for r in rows}==set(baseline),(year,'INN mismatch')
        assert len(rows)==len(set(r['inn'] for r in rows))
        for r in rows:
            assert valid_inn(r['inn']) and len(r['name'])<=500
            assert r['name']==baseline[r['inn']]['name']
            assert r['region_code']==baseline[r['inn']]['region_code']
            assert r['okved_code']==baseline[r['inn']]['okved_code']
            assert r['sme_category'] in {'MICRO','SMALL','MEDIUM'}
            count=r['employee_count']
            assert (count=='' and r['employee_year']=='') or (count.isdecimal() and r['employee_year']==str(year))
            if count:assert 0<=int(count)<=2_000_000_000
    summary={'cohort':1000,'per_year':{},'transitions':{},'crm':{}}
    keyed={year:{r['inn']:r for r in rows} for year,rows in years.items()}
    for year,rows in years.items():
        summary['per_year'][str(year)]=dict(Counter(band(r['employee_count']) for r in rows))
    for a,b in [(2023,2024),(2024,2025)]:
        trans=Counter((band(keyed[a][inn]['employee_count']),band(keyed[b][inn]['employee_count'])) for inn in baseline)
        assert sum(trans.values())==1000
        for pair in [('S1','S2'),('S2','S1'),('S2','S3'),('S3','S2')]:
            assert trans[pair]>=12,(a,b,pair,trans[pair])
        summary['transitions'][f'{a}_{b}']={f'{x}_to_{y}':n for (x,y),n in sorted(trans.items())}

    for year in (2024,2025):
        enrich=load(f'{year}_enrichment.csv')
        assert len(enrich)==1000 and len({r['inn'] for r in enrich})==1000
        assert set(r['inn'] for r in enrich)==set(baseline)
        for r in enrich:
            assert set(r)=={'inn','registration_date','annual_income','income_year'}
            assert date.fromisoformat(r['registration_date'])<date(year+1,7,15)
            assert r['income_year']==str(year)
            amount=Decimal(r['annual_income'])
            assert Decimal(0)<=amount<=Decimal('9999999999999999.99')
            assert amount.as_tuple().exponent>=-2
    crm=load('2025_crm_B2B_PAYROLL.csv',delimiter=';')
    assert len(crm)==1000 and set(crm[0])=={'inn','scenario','contact_date','status','result_date','document_ref'}
    assert len({(r['inn'],r['scenario'],r['contact_date']) for r in crm})==1000
    assert {r['inn'] for r in crm}==set(baseline)
    for r in crm:
        assert r['scenario'] in {'B2B','PAYROLL'}
        assert r['status'] in {'WON','LOST','CONTACTED'}
        when=date.fromisoformat(r['contact_date'])
        assert date(2026,8,10)<when<=date(2026,12,7)
        if r['status']=='CONTACTED':assert r['result_date']==''
        else: assert when<=date.fromisoformat(r['result_date'])<=date(2026,12,7)
        assert len(r['document_ref'])<=200
    for scenario in ('B2B','PAYROLL'):
        rows=[r for r in crm if r['scenario']==scenario]
        assert len(rows)==500
        labeled=[r for r in rows if r['status'] in ('WON','LOST')]
        train=[r for r in labeled if r['contact_date']<'2026-11-01']
        test=[r for r in labeled if r['contact_date']>='2026-11-01']
        assert len(train)>=60 and len(test)>=20
        assert all(r['result_date']<'2026-11-01' for r in train)
        assert set(r['contact_date'][0:7] for r in rows)=={'2026-09','2026-10','2026-11'}
        assert min(Counter(r['status'] for r in train).values())>=10
        assert min(Counter(r['status'] for r in test).values())>=5
        summary['crm'][scenario]={'rows':500,'train':len(train),'test':len(test),
              'status_counts':dict(Counter(r['status'] for r in rows))}
    edge=load('2025_boundary_quality_cases.csv')
    assert len(edge)==30
    assert {band(r['employee_count']) for r in edge}.issuperset({'MISSING_DATA','NO_EMPLOYEES','S1','S2','S3'})
    assert not {r['inn'] for r in edge}.intersection(baseline)
    assert len(list((ROOT/'negative_tests').glob('*.csv')))==10
    json_path=ROOT/'reports/verification.json'
    json_path.write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    print('Проверка DATA-03: OK')
    for y,c in summary['per_year'].items():print(y,dict(sorted(c.items())))
    for sc,stat in summary['crm'].items():print(sc,stat)
    print('Отчёт:',json_path)

if __name__=='__main__':verify()
