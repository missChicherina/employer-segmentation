"""No browser needed: verify all legacy pages remain reachable in grouped navigation."""
from html.parser import HTMLParser
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]


class Inspector(HTMLParser):
    def __init__(self):
        super().__init__()
        self.nav=[];self.pages=[];self.groups=0;self.steps=[];self.ids=[]

    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=='details' and 'nav-group' in a.get('class',''):
            self.groups+=1
        if tag=='button' and 'nav-button' in a.get('class',''):
            self.nav.append(a.get('data-page'))
        if tag=='button' and 'workflow-link' in a.get('class',''):
            self.steps.append(a.get('data-target'))
        if tag=='section' and 'page' in a.get('class','').split():
            self.pages.append(a.get('id','').removeprefix('page-'))
        if 'id' in a:
            self.ids.append(a['id'])


def test_all_seventeen_sections_remain_accessible():
    p=Inspector();p.feed((ROOT/'static/index.html').read_text('utf-8'))
    assert p.groups==4
    assert len(p.nav)==17 and len(set(p.nav))==17
    assert set(p.nav)==set(p.pages)
    assert p.steps==['upload','analysis','ml-showcase','selections']
    assert len(p.ids)==len(set(p.ids))


def test_demos_have_independent_experiment_buttons_and_disclaimer():
    text=(ROOT/'static/index.html').read_text('utf-8')
    for x in ('bank-demo-payroll-run','bank-demo-b2b-run','bank-demo-result'):
        assert f'id="{x}"' in text
    assert 'сгенерированных записях' in text
