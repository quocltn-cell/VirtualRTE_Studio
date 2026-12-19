import json,shutil,subprocess
from pathlib import Path
import pytest
from vrte.analyzer import analyze,Error
from vrte.generator import generate,build,validate
from vrte.engine import run_test,import_excel,Session,executable
DEMO=Path(__file__).resolve().parents[1]/'demo'
@pytest.fixture
def sample(tmp_path):
    r=tmp_path/'codegen';shutil.copytree(DEMO/'codegen',r);return r,tmp_path/'output'
def test_pipeline(sample):
    root,out=sample;m=analyze(root,out);assert m['stats']['cells']==4;assert len(m['swcs'])==3
    cell=next(c for c in m['cells'] if c['owner']=='Sub/Prod');assert len(cell['consumers'])==3
    generate(out);exe=build(out,log=lambda _:None)
    t=json.loads((DEMO/'testcases.json').read_text())[0];r=run_test(out,t);assert r['status']=='PASS';assert Path(r['trace']).read_text().splitlines()[1].startswith('0.000000,')
    ex=import_excel(m,[DEMO/'testcases.xlsx'],[DEMO/'common.xlsx'],DEMO/'parameters.m');assert run_test(out,ex[0])['status']=='PASS'
    t['expectations'][0]['value']=99;assert run_test(out,t)['status']=='FAIL'
    with Session(exe) as s:
        with pytest.raises(Error):s.command('set EXT_Input Input Value 65536')
        s.command('force EXT_Input Input Value 5')
        with pytest.raises(Error):s.command('set EXT_Input Input Value 3')
        s.command('release EXT_Input Input Value');s.command('set EXT_Input Input Value 3')
    (root/'src/Producer_autosar_rtw/Producer.c').open('a').write('\n/* changed */\n')
    with pytest.raises(Error,match='Codegen changed'):executable(out)
def test_unsupported(sample):
    r,o=sample;p=r/'src/Producer_autosar_rtw/Producer.c';p.write_text(p.read_text().replace('Rte_Read_External_In_Value','Rte_Call_External_In_Value'));m=analyze(r,o);assert m['unsupported_rte'];
    with pytest.raises(Error,match='Unsupported RTE'):generate(o)
def test_missing_connector(sample):
    import xml.etree.ElementTree as ET
    r,o=sample;p=r/'arxml/demo.arxml';tree=ET.parse(p);ns={'a':'http://autosar.org/schema/r4.0'}
    for parent in tree.findall('.//a:CONNECTORS',ns):
        for c in list(parent):
            if c.findtext('a:SHORT-NAME',namespaces=ns)=='ToCons':parent.remove(c)
    tree.write(p);m=analyze(r,o);assert any(c['unverified'] for c in m['cells']);
    with pytest.raises(Error,match='unverified'):generate(o)
def test_missing_macro(sample):
    r,o=sample;m=analyze(r,o)
    with pytest.raises(Error,match='Missing/recursive macro'):import_excel(m,[DEMO/'testcases.xlsx'])
