"""Fixture-only tests of multi-year cohort extraction, never calls FNS."""
from datetime import date
from io import BytesIO
import zipfile
import xml.etree.ElementTree as ET
import pytest

from services.fns_historical_cohort import normalize_cohort, scan_cohort_archive, merge_cohort_reports


def _parse(blob, snap):
    root=ET.fromstring(blob)
    rows=[]
    for document in root.findall('Документ'):
        org=document.find('ОргВклМСП')
        n=int(document.attrib['ССЧР'])
        rows.append({'inn':org.attrib['ИННЮЛ'], 'name':org.attrib['НаимОрг'],
            'employee_count':n, 'employee_year':snap.year-1,
            'region_code':'77','okved_code':'62.01'})
    return rows, 0


def _archive(snapshot, counts):
    stamp=snapshot.strftime('%d.%m.%Y')
    data=['<?xml version="1.0" encoding="utf-8"?><Файл>']
    for inn,count in counts.items():
        data.append(f'<Документ ДатаСост="{stamp}" КатСубМСП="1" ССЧР="{count}"><ОргВклМСП ИННЮЛ="{inn}" НаимОрг="Пример" ОГРН="1027700123456"/><СведМН КодРегион="77"/><СвОКВЭД><СвОКВЭДОсн КодОКВЭД="62.01"/></СвОКВЭД></Документ>')
    data.append('</Файл>')
    buf=BytesIO()
    with zipfile.ZipFile(buf,'w',compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr('part_01.xml',''.join(data).encode('utf-8'))
    buf.seek(0)
    return zipfile.ZipFile(buf)


def test_same_inn_different_reporting_years_makes_panel():
    inn='7707083893'; reports=[]
    for year,count in [(2023,8),(2024,22),(2025,31)]:
        snap=date(year+1,8,10)
        with _archive(snap,{inn:count}) as z:
            r=scan_cohort_archive(z,snap,normalize_cohort([inn]),parser=_parse)
            assert r['complete_scan'] and r['all_targets_found']
            reports.append(r)
    p=merge_cohort_reports(reports)
    assert p['inns_with_three_or_more_years']==1
    assert p['distinct_reporting_years']==[2023,2024,2025]
    assert [r['employee_count'] for r in p['observations']]==[8,22,31]
    assert all(r['features_verified_prior'] is False for r in p['observations'])


def test_duplicate_month_in_same_reporting_year_is_not_new_year():
    inn='7707083893'; reports=[]
    for snap in (date(2026,8,10),date(2026,9,10)):
        with _archive(snap,{inn:11}) as z: reports.append(scan_cohort_archive(z,snap,{inn},parser=_parse))
    panel=merge_cohort_reports(reports)
    assert panel['distinct_reporting_years']==[2025]
    assert panel['duplicate_publications_ignored']==1


def test_incomplete_scan_does_not_claim_absence():
    inn='7707083893'
    with _archive(date(2026,8,10),{inn:10}) as z:
        report=scan_cohort_archive(z,date(2026,8,10),{inn,'7707329152'},max_uncompressed_bytes=1,parser=_parse)
    assert not report['complete_scan'] and report['limited']
    assert report['found']==0


def test_reject_duplicate_cohort():
    with pytest.raises(ValueError,match='повторные'): normalize_cohort(['7707083893','7707083893'])
