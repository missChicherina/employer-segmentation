"""V19 official publication parser and bounded XML import checks, offline."""
import importlib
import sys
import types
from datetime import date
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]

@pytest.fixture()
def fns(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT))
    db = types.ModuleType('database')
    db.engine = Mock()
    monkeypatch.setitem(sys.modules, 'database', db)
    service = types.ModuleType('import_service')
    service.save_import = Mock(return_value={"batch_id": 12, "status": "COMPLETED", "observations_created": 1, "employers_created": 1, "employers_reused": 0, "snapshot_date": "2026-11-10"})
    service.validate_row = lambda row, snapshot: row if row['inn'] == '7707083893' else (_ for _ in ()).throw(ValueError('Invalid INN'))
    monkeypatch.setitem(sys.modules, 'import_service', service)
    sys.modules.pop('services.fns_auto_service', None)
    sys.modules.pop('api.fns_auto', None)
    mod = importlib.import_module('services.fns_auto_service')
    yield mod, service
    sys.modules.pop('services.fns_auto_service', None)
    sys.modules.pop('api.fns_auto', None)


def test_archive_links_only_official(fns):
    mod,_ = fns
    links = [
        'https://file.nalog.ru/opendata/7707329152-rsmp/data-10112026-structure-12052026.zip',
        '/opendata/7707329152-rsmp/data-10102026-structure-12052026.zip',
        'https://evil.test/opendata/7707329152-rsmp/data-10122026-structure-12052026.zip',
        'http://file.nalog.ru/opendata/7707329152-rsmp/data-10122026-structure-12052026.zip',
        'https://file.nalog.ru/other/data-10122026-structure-12052026.zip',
        'https://file.nalog.ru/opendata/7707329152-rsmp/data-50112026-structure-12052026.zip',
    ]
    got = mod._archive_candidates(links)
    assert [x[0].isoformat() for x in got] == ['2026-11-10','2026-10-10']
    assert all(x[2].startswith(mod.FILE_PREFIX) for x in got)


def test_publication_display(fns,monkeypatch):
    mod,_ = fns
    monkeypatch.setattr(mod,'_read_passport', lambda: [mod.FILE_PREFIX+'data-10112026-structure-12052026.zip'])
    result = mod.latest_publication()
    assert result['snapshot_date'] == '2026-11-10'
    assert result['sample_only'] is True


def test_xml_sample_and_no_invented_data(fns):
    mod,_ = fns
    xml = '''<?xml version="1.0" encoding="utf-8"?>
    <Файл><Документ ДатаСост="10.11.2026" КатСубМСП="1" ССЧР="7"><ОргВклМСП ИННЮЛ="7707083893" НаимОрг="ООО ТЕСТ" ОГРН="1027700132195"/><СведМН КодРегион="77"/><СвОКВЭД><СвОКВЭДОсн КодОКВЭД="62.01"/></СвОКВЭД></Документ>
    <Документ ДатаСост="10.11.2026" КатСубМСП="2"><ОргВклМСП ИННЮЛ="0000000000" НаимОрг="Неверная запись"/></Документ>
    <Документ ДатаСост="10.11.2026" КатСубМСП="1"><ИПВклМСП ИННФЛ="123456789012"/></Документ></Файл>'''.encode()
    rows, rejected = mod._rows_from_xml(xml, date(2026,11,10))
    assert len(rows) == 1 and rejected == 1
    assert rows[0]['employee_year'] == '2025'
    assert rows[0]['employee_count'] == '7'
    assert rows[0]['registration_date'] == '' and rows[0]['annual_income'] == ''
    assert rows[0]['okved_code'] == '62.01'
    assert mod._employee_year(date(2026, 5, 10)) == 2024
    assert mod._employee_year(date(2026, 7, 10)) == 2025


def test_reject_unsafe_and_wrong_date(fns):
    mod,_ = fns
    with pytest.raises(ValueError):
        mod._rows_from_xml(b'<!DOCTYPE foo [<!ENTITY bad SYSTEM "file:///etc/passwd">]><foo/>', date(2026,11,10))
    rows, rejected = mod._rows_from_xml(b'<F><Dokument/><\xd0\x94\xd0\xbe\xd0\xba\xd1\x83\xd0\xbc\xd0\xb5\xd0\xbd\xd1\x82 \xd0\x94\xd0\xb0\xd1\x82\xd0\xb0\xd0\xa1\xd0\xbe\xd1\x81\xd1\x82="01.10.2026"><\xd0\x9e\xd1\x80\xd0\xb3\xd0\x92\xd0\xba\xd0\xbb\xd0\x9c\xd0\xa1\xd0\x9f/></\xd0\x94\xd0\xbe\xd0\xba\xd1\x83\xd0\xbc\xd0\xb5\xd0\xbd\xd1\x82></F>', date(2026,11,10))
    assert not rows and rejected == 1


def test_bounded_selection_and_duplicates(fns, monkeypatch):
    mod, importservice = fns
    class Info:
        def __init__(self,name):
            self.filename=name; self.file_size=300
    class Zip:
        def __enter__(self):return self
        def __exit__(self,*a):pass
        def infolist(self): return [Info('a.xml'),Info('b.xml')]
        def read(self,filename):return filename.encode()
    monkeypatch.setattr(mod, '_get_remotezip', lambda: lambda *args,**kwargs:Zip())
    monkeypatch.setattr(mod, '_rows_from_xml', lambda blob,snapshot: ([{'inn':'7707083893'}],0))
    rows, info = mod._collect_sample('https://file.nalog.ru/example.zip',date(2026,11,10),5)
    assert len(rows)==1 and info['xml_members_read']==2 and not info['truncated_to_limit']
    with pytest.raises(ValueError):mod.import_latest_sample(1001,'2026-11-10')


def test_api_contract(fns, monkeypatch):
    mod,_=fns
    monkeypatch.setattr(mod,'latest_publication', lambda: {'snapshot_date':'2026-11-10','filename':'fns.zip'})
    monkeypatch.setattr(mod,'import_latest_sample', lambda limit, expected_snapshot:{'batch_id':22,'limit':limit,'expected_snapshot':expected_snapshot})
    api = importlib.import_module('api.fns_auto')
    app=FastAPI(); app.include_router(api.router)
    cli=TestClient(app)
    assert cli.get('/api/fns-auto/latest').json()['snapshot_date']=='2026-11-10'
    r=cli.post('/api/fns-auto/import',json={'limit':250,'expected_snapshot':'2026-11-10'})
    assert r.status_code==201 and r.json()['batch_id']==22
    assert cli.post('/api/fns-auto/import',json={'limit':5001,'expected_snapshot':'2026-11-10'}).status_code==422
