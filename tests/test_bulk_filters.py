"""HTTP and validation checks for bulk additions, independent of PostgreSQL."""
import pytest
from fastapi.testclient import TestClient
from main import app
from api import selections
from services import selection_service

client = TestClient(app)
PATH = '/api/selections/12/bulk-add'


def test_route_registered_with_post():
    assert 'post' in app.openapi()['paths']['/api/selections/{selection_id}/bulk-add']


def test_preview_http_contract(monkeypatch):
    received = {}
    def stub(selection_id, **filters):
        received.update(selection_id=selection_id, **filters)
        return {'selection_id':selection_id,'matched':682,'already_selected':1,'added':0,'preview':True}
    monkeypatch.setattr(selections.service, 'bulk_add_by_filters', stub)
    response = client.post(PATH, json={'segment':'S1','region_code':'52','okved_class':'46','preview':True})
    assert response.status_code == 200
    assert response.json()['matched'] == 682
    assert received == {'selection_id':12,'segment':'S1','region_code':'52','okved_class':'46','preview':True}


def test_insert_http_contract(monkeypatch):
    monkeypatch.setattr(selections.service,'bulk_add_by_filters', lambda *a, **kw: {'matched':53,'already_selected':5,'added':48,'preview':False})
    response=client.post(PATH,json={'segment':'S2'})
    assert response.status_code==200
    assert response.json()['added']==48


def test_unknown_selection_distinct_from_missing_route(monkeypatch):
    def stub(*a,**kw): raise LookupError('Подборка не найдена.')
    monkeypatch.setattr(selections.service,'bulk_add_by_filters',stub)
    response=client.post(PATH,json={'segment':'S1'})
    assert response.status_code==404
    assert response.json()['detail']=='Подборка не найдена.'


def test_bad_filter_returns_422(monkeypatch):
    def stub(*a,**kw): raise ValueError('Некорректный сегмент.')
    monkeypatch.setattr(selections.service,'bulk_add_by_filters',stub)
    response=client.post(PATH,json={'segment':'BAD'})
    assert response.status_code==422
    assert response.json()['detail']=='Некорректный сегмент.'


def test_payload_validation():
    assert client.post(PATH,json={'preview':'not_a_bool','segment':'S1'}).status_code==422


@pytest.mark.parametrize('kwargs', [
    {}, {'segment':'WRONG'}, {'region_code':'5'},
    {'okved_class':'56.10'}, {'segment':'S1','region_code':'AB'},
    {'region_code':'５２'}, {'okved_class':'*2'},
])
def test_reject_invalid_service_filters(kwargs):
    with pytest.raises(ValueError):
        selection_service.bulk_add_by_filters(12, **kwargs)


def test_allowed_missing_value_does_not_fail_validation(monkeypatch):
    class Rollback(Exception): pass
    class FakeSession:
        def __init__(self,*a,**kw): pass
        def __enter__(self): return self
        def __exit__(self,*a): return False
        def begin(self): return self
        def execute(self, statement, parameters):
            assert parameters['region'] == 'Не указан'
            raise Rollback
    monkeypatch.setattr(selection_service,'Session',FakeSession)
    monkeypatch.setattr(selection_service,'_selection',lambda sess,id: {'batch_id':6,'run_id':8})
    with pytest.raises(Rollback):
        selection_service.bulk_add_by_filters(12,region_code='Не указан',preview=True)
