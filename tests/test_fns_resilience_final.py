from datetime import date
from io import BytesIO
from pathlib import Path
import zipfile
import pytest
from services.fns_historical_cohort import scan_cohort_archive
from services.fns_scan_transport import RetryRemoteZip, checkpoint_key, load_checkpoint, save_checkpoint

INN='7707083893'

def _zip():
    f=BytesIO()
    with zipfile.ZipFile(f,'w') as z:
        z.writestr('a.xml',b'a')
        z.writestr('b.xml',b'b')
    f.seek(0)
    return zipfile.ZipFile(f)

def _parser(data,snapshot):
    if data==b'b':
        return [dict(inn=INN,employee_count=10)],0
    return [],0

def test_resume_after_single_member_network_failure(tmp_path):
    path=tmp_path/'point.json'
    key=checkpoint_key('https://example.org/foo.zip','2025-08-10',{INN})
    class Flaky:
        fail_once=True
        def __init__(self,zip): self.zip=zip
        def infolist(self): return self.zip.infolist()
        def read(self,name):
            if name=='b.xml' and self.fail_once:
                self.fail_once=False
                raise OSError('network')
            return self.zip.read(name)
    with _zip() as z:
        src=Flaky(z)
        def save(state):save_checkpoint(path,key,state)
        with pytest.raises(OSError):
            scan_cohort_archive(src,date(2025,8,10),{INN},parser=_parser,on_progress=save)
        resume=load_checkpoint(path,key)
        assert resume['processed_members']==['a.xml']
        report=scan_cohort_archive(src,date(2025,8,10),{INN},parser=_parser,resume_state=resume,on_progress=save)
    assert report['complete_scan'] and report['found']==1
    assert report['xml_members_read']==2

def test_checkpoint_is_tied_to_source_and_cohort(tmp_path):
    p=tmp_path/'p.json'
    save_checkpoint(p,'abc',dict(processed_members=['a.xml']))
    with pytest.raises(ValueError):load_checkpoint(p,'other')

def test_remote_retry_reopens_handle():
    calls=[]
    class Source:
        def __init__(self,fail):self.fail=fail
        def read(self,name):
            if self.fail:raise TimeoutError('slow')
            return b'ok'
        def close(self):calls.append('close')
    def factory(url,timeout):
        calls.append('open')
        return Source(len([x for x in calls if x=='open'])==1)
    with RetryRemoteZip('https://x',factory=factory,attempts=2,sleep=lambda x:None) as r:
        assert r.read('part.xml')==b'ok'
    assert calls.count('open')==2
    assert calls.count('close')==2

def test_retry_exhaustion_is_explicit():
    class Broken:
        def read(self,name):raise TimeoutError('slow')
        def close(self):pass
    with RetryRemoteZip('https://x',factory=lambda *a,**k:Broken(),attempts=2,sleep=lambda x:None) as r:
        with pytest.raises(OSError,match='после 2 попыток'):r.read('part.xml')
