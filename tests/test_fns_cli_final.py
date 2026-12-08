from datetime import date
from pathlib import Path
from types import ModuleType
from io import BytesIO
import json
import re
import zipfile
import sys

def test_local_archive_end_to_end_offline_without_db(tmp_path,monkeypatch):
    import scripts.build_fns_cohort as cli
    fake=ModuleType('services.fns_auto_service')
    fake.ARCHIVE_PATTERN=re.compile(r'^data-(\d{8})-structure-(\d{8})\.zip$')
    fake._rows_from_xml=lambda data,snapshot: ([dict(inn='7707083893',name='Тест',employee_count=5,
        sme_category='MICRO',region_code='77',okved_code='62.01')],0)
    monkeypatch.setitem(sys.modules,'services.fns_auto_service',fake)
    innfile=tmp_path/'inns.txt'
    innfile.write_text('7707083893',encoding='utf-8')
    archive=tmp_path/'data-10082023-structure-10062023.zip'
    with zipfile.ZipFile(archive,'w') as z:z.writestr('file.xml',b'fixture')
    output=tmp_path/'output'
    code=cli.main(['--inn-file',str(innfile),'--year','2022',
        '--local-archive',f'2022={archive}','--output',str(output)])
    assert code==0
    metadata=json.loads((output/'provenance.json').read_text(encoding='utf-8'))
    assert metadata['archive_reports'][0]['reporting_year']==2022
    assert metadata['archive_reports'][0]['transport']=='local'
    assert metadata['training_approved'] is False
    assert '7707083893' in (output/'panel.csv').read_text(encoding='utf-8-sig')


def test_local_file_mismatch_year_denied(tmp_path,monkeypatch):
    import scripts.build_fns_cohort as cli
    fake=ModuleType('services.fns_auto_service')
    fake.ARCHIVE_PATTERN=re.compile(r'^data-(\d{8})-structure-(\d{8})\.zip$')
    monkeypatch.setitem(sys.modules,'services.fns_auto_service',fake)
    path=tmp_path/'data-10082023-structure-10062023.zip'
    with zipfile.ZipFile(path,'w'):pass
    (tmp_path/'inns.txt').write_text('7707083893')
    import pytest
    with pytest.raises(SystemExit):
        cli.main(['--inn-file',str(tmp_path/'inns.txt'),'--year','2023',
                 '--local-archive',f'2023={path}'])
