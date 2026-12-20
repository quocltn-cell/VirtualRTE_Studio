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

def test_duplicate_full_arxml(sample):
    r,o=sample;original=r/'arxml/demo.arxml';copy=r/'arxml/duplicate.arxml'
    baseline=analyze(r,o)
    copy.write_bytes(original.read_bytes())
    m=analyze(r,o)
    assert m['stats']['arxml_duplicates']>0
    for k in ('swcs','cells','runnables','signals','eoc','errors','unsupported_rte'):
        assert m[k]==baseline[k]
    assert copy.read_bytes()==original.read_bytes()
    assert all(d['first_file']==str(original) and d['duplicate_file']==str(copy) for d in m['arxml_duplicates'])
    generate(o);build(o,log=lambda _:None)
    assert run_test(o,json.loads((DEMO/'testcases.json').read_text())[0])['status']=='PASS'

def timing_xml(body,uuid='first'):
    return ('<AUTOSAR xmlns="http://autosar.org/schema/r4.0"><AR-PACKAGES>'
            '<AR-PACKAGE><SHORT-NAME>Timing</SHORT-NAME><ELEMENTS>'
            f'<SW-COMPONENT-TIMING UUID="{uuid}"><SHORT-NAME>CVC_Architecture_timing</SHORT-NAME>'
            f'{body}</SW-COMPONENT-TIMING></ELEMENTS></AR-PACKAGE></AR-PACKAGES></AUTOSAR>')

def test_duplicate_timing_uuid_format(sample):
    r,o=sample;first=r/'arxml/timing_a.arxml';second=r/'arxml/timing_b.arxml'
    first.write_text(timing_xml('<CATEGORY>TEST</CATEGORY>'))
    second.write_text(timing_xml('\n  <CATEGORY> TEST </CATEGORY>\n',uuid='second'))
    m=analyze(r,o)
    assert m['arxml_duplicates']==[{'path':'/Timing/CVC_Architecture_timing','tag':'SW-COMPONENT-TIMING','first_file':str(first),'duplicate_file':str(second)}]
    assert m['stats']['arxml_duplicates']==1
    assert json.loads((o/'manifest.json').read_text())['arxml_duplicates']==m['arxml_duplicates']

@pytest.mark.parametrize('body', ['<CATEGORY>OTHER</CATEGORY>', '<CATEGORY DEST="DIFFERENT">TEST</CATEGORY>'])
def test_conflicting_timing(sample,body):
    r,o=sample;first=r/'arxml/timing_a.arxml';second=r/'arxml/timing_b.arxml'
    first.write_text(timing_xml('<CATEGORY>TEST</CATEGORY>'))
    second.write_text(timing_xml(body))
    with pytest.raises(Error,match='Conflicting ARXML path /Timing/CVC_Architecture_timing') as ex:analyze(r,o)
    assert str(first) in str(ex.value) and str(second) in str(ex.value)
    assert 'different SW-COMPONENT-TIMING definitions' in str(ex.value)

def test_conflicting_object_type(sample):
    r,o=sample;first=r/'arxml/timing_a.arxml';second=r/'arxml/timing_b.arxml'
    first.write_text(timing_xml('<CATEGORY>TEST</CATEGORY>'))
    second.write_text(timing_xml('<CATEGORY>TEST</CATEGORY>').replace('SW-COMPONENT-TIMING','SYSTEM-TIMING'))
    with pytest.raises(Error,match='object type mismatch') as ex:analyze(r,o)
    assert str(first) in str(ex.value) and str(second) in str(ex.value)

def test_split_package(sample):
    import xml.etree.ElementTree as ET
    r,o=sample;p=r/'arxml/demo.arxml';tree=ET.parse(p);ns={'a':'http://autosar.org/schema/r4.0'}
    elems=tree.find('.//a:ELEMENTS',ns);consumer=next(e for e in elems if e.findtext('a:SHORT-NAME',namespaces=ns)=='Consumer')
    elems.remove(consumer);tree.write(p)
    fragment=ET.fromstring('<AUTOSAR xmlns="http://autosar.org/schema/r4.0"><AR-PACKAGES><AR-PACKAGE><SHORT-NAME>Demo</SHORT-NAME><ELEMENTS/></AR-PACKAGE></AR-PACKAGES></AUTOSAR>')
    fragment.find('.//a:ELEMENTS',ns).append(consumer);ET.ElementTree(fragment).write(r/'arxml/fragment.arxml')
    m=analyze(r,o);assert len(m['swcs'])==3;assert len(m['cells'])==4;assert not m['errors'];assert not m['arxml_duplicates']

def vfb_xml(base, nodes):
    def node(n, component, runnable, successors):
        succ=''.join(f'<SUCCESSOR-REF>/Timing/CVC_Architecture_timing/EOC/{s}</SUCCESSOR-REF>' for s in successors)
        return (f'<EOC-EXECUTABLE-ENTITY-REF><SHORT-NAME>{n}</SHORT-NAME>'
                f'<COMPONENT-IREF><TARGET-COMPONENT-REF>{component}</TARGET-COMPONENT-REF></COMPONENT-IREF>'
                f'<EXECUTABLE-REF>{runnable}</EXECUTABLE-REF><SUCCESSOR-REFS>{succ}</SUCCESSOR-REFS>'
                '</EOC-EXECUTABLE-ENTITY-REF>')
    return ('<AUTOSAR xmlns="http://autosar.org/schema/r4.0"><AR-PACKAGES><AR-PACKAGE>'
            '<SHORT-NAME>Timing</SHORT-NAME><ELEMENTS><VFB-TIMING>'
            '<SHORT-NAME>CVC_Architecture_timing</SHORT-NAME><TIMING-REQUIREMENTS>'
            '<EXECUTION-ORDER-CONSTRAINT><SHORT-NAME>EOC</SHORT-NAME>'
            f'<BASE-COMPOSITION-REF>{base}</BASE-COMPOSITION-REF><ORDERED-ELEMENTS>'
            +''.join(node(*x) for x in nodes)+
            '</ORDERED-ELEMENTS></EXECUTION-ORDER-CONSTRAINT></TIMING-REQUIREMENTS>'
            f'<COMPONENT-REF>{base}</COMPONENT-REF></VFB-TIMING></ELEMENTS></AR-PACKAGE></AR-PACKAGES></AUTOSAR>')

def test_vfb_fragments(sample):
    r,o=sample
    prod=('P','/Demo/Inner/Prod','/Demo/Producer/IB/Run',['C'])
    cons=('C','/Demo/Top/Cons','/Demo/Consumer/IB/Run',['O'])
    obs=('O','/Demo/Top/Obs','/Demo/Observer/IB/Run',[])
    first=r/'arxml/Body_Integration_timing.arxml'
    second=r/'arxml/CVC_Architecture_timing.arxml'
    first.write_text(vfb_xml('/Demo/Top',[prod,cons]))
    second.write_text(vfb_xml('/Demo/Top',[cons,obs]))
    snapshots=[p.read_bytes() for p in (first,second)]
    m=analyze(r,o)
    assert not m['errors']
    assert len(m['arxml_vfb_fragments'])==1
    assert m['vfb_eoc_edges']==[['Sub/Prod:Run','Cons:Run'],['Cons:Run','Obs:Run']]
    assert not [x for x in m['unverified'] if x['category']=='VFB timing']
    assert [p.read_bytes() for p in (first,second)]==snapshots
    generate(o);build(o,log=lambda _:None)
    assert run_test(o,json.loads((DEMO/'testcases.json').read_text())[0])['status']=='PASS'

def test_vfb_different_composition_scopes(sample):
    r,o=sample
    (r/'arxml/a.arxml').write_text(vfb_xml('/Demo/Inner',[('P','/Demo/Inner/Prod','/Demo/Producer/IB/Run',[])]))
    (r/'arxml/b.arxml').write_text(vfb_xml('/Demo/Top',[('P','/Demo/Top/Cons','/Demo/Consumer/IB/Run',[])]))
    m=analyze(r,o)
    assert len(m['arxml_vfb_fragments'])==1
    assert not m['errors']
    assert not [x for x in m['unverified'] if x['category']=='VFB timing']
    assert not m['vfb_eoc_edges']

def test_vfb_conflicting_mapping(sample):
    r,o=sample
    (r/'arxml/a.arxml').write_text(vfb_xml('/Demo/Top',[('P','/Demo/Inner/Prod','/Demo/Producer/IB/Run',[])]))
    (r/'arxml/b.arxml').write_text(vfb_xml('/Demo/Top',[('P','/Demo/Top/Cons','/Demo/Consumer/IB/Run',[])]))
    m=analyze(r,o)
    assert any('Conflicting VFB executable mapping' in x for x in m['errors'])
    with pytest.raises(Error,match='Conflicting VFB executable mapping'):generate(o)

def test_vfb_unresolved_successor(sample):
    r,o=sample
    (r/'arxml/a.arxml').write_text(vfb_xml('/Demo/Top',[('P','/Demo/Inner/Prod','/Demo/Producer/IB/Run',['Missing'])]))
    m=analyze(r,o)
    assert not m['vfb_eoc_edges']
    assert any('Successor reference unresolved' in x['reason'] for x in m['unverified'])

def test_vfb_cycle(sample):
    r,o=sample
    (r/'arxml/a.arxml').write_text(vfb_xml('/Demo/Top',[('P','/Demo/Inner/Prod','/Demo/Producer/IB/Run',['C'])]))
    (r/'arxml/b.arxml').write_text(vfb_xml('/Demo/Top',[('C','/Demo/Top/Cons','/Demo/Consumer/IB/Run',['P'])]))
    m=analyze(r,o)
    assert len(m['vfb_eoc_edges'])==2
    with pytest.raises(Error,match='Cyclic EOC'):generate(o)

def edit_demo_port(root, swc, port_name, edit):
    import xml.etree.ElementTree as ET
    file=root/'arxml/demo.arxml'
    tree=ET.parse(file)
    # Namespace normalization is equivalent to the analyzer's input handling.
    for e in tree.iter(): e.tag=e.tag.split('}')[-1]
    obj=next(e for e in tree.iter() if e.tag=='APPLICATION-SW-COMPONENT-TYPE' and e.findtext('SHORT-NAME')==swc)
    parent=obj.find('PORTS')
    port=next((p for p in parent if p.findtext('SHORT-NAME')==port_name),None)
    edit(tree,parent,port)
    tree.write(file,encoding='utf-8',xml_declaration=True)
    return file

def test_unused_missing_interface(sample):
    import xml.etree.ElementTree as ET
    r,o=sample
    file=edit_demo_port(r,'Producer','Unused',lambda tree,parent,port:parent.append(ET.fromstring('<P-PORT-PROTOTYPE><SHORT-NAME>Unused</SHORT-NAME></P-PORT-PROTOTYPE>')))
    before=file.read_bytes()
    m=analyze(r,o)
    assert not m['errors'] and len(m['cells'])==4
    d=m['port_interface_issues'][0]
    assert d['port_ref']=='/Demo/Producer/Unused' and d['source']==str(file)
    assert 'Missing PROVIDED-INTERFACE-TREF' in d['reason']
    assert json.loads((o/'port_diagnostics.json').read_text())['issues']==m['port_interface_issues']
    assert file.read_bytes()==before
    generate(o)

def test_missing_connected_interface_blocks(sample):
    r,o=sample
    file=edit_demo_port(r,'Producer','Feedback',lambda tree,parent,port:port.remove(port.find('PROVIDED-INTERFACE-TREF')))
    m=analyze(r,o)
    assert any('Connected port has unresolved/unsupported interface' in x and '/Demo/Producer/Feedback' in x and str(file) in x for x in m['errors'])
    assert any('Unresolved RTE' in x and '/Demo/Producer/Feedback' in x for x in m['errors'])
    with pytest.raises(Error,match='Connected port'):generate(o)

@pytest.mark.parametrize('swc,port_name,field,comspec',[
    ('Producer','Feedback','PROVIDED-INTERFACE-TREF','PROVIDED-COM-SPECS'),
    ('Producer','External_In','REQUIRED-INTERFACE-TREF','REQUIRED-COM-SPECS')])
def test_explicit_comspec_recovers_interface(sample,swc,port_name,field,comspec):
    import xml.etree.ElementTree as ET
    r,o=sample
    def edit(tree,parent,port):
        port.remove(port.find(field))
        port.append(ET.fromstring(f'<{comspec}><NONQUEUED-COM-SPEC><DATA-ELEMENT-REF DEST="VARIABLE-DATA-PROTOTYPE">/Demo/Data/Value</DATA-ELEMENT-REF></NONQUEUED-COM-SPEC></{comspec}>'))
    edit_demo_port(r,swc,port_name,edit)
    m=analyze(r,o)
    assert not m['errors'] and len(m['cells'])==4
    assert m['port_interface_recovered'][0]['interface']=='/Demo/Data'
    generate(o);build(o,log=lambda _:None)
    assert run_test(o,json.loads((DEMO/'testcases.json').read_text())[0])['status']=='PASS'

def test_no_inference_from_bad_reference(sample):
    import xml.etree.ElementTree as ET
    r,o=sample
    def edit(tree,parent,port):
        port.remove(port.find('PROVIDED-INTERFACE-TREF'))
        port.append(ET.fromstring('<PROVIDED-COM-SPECS><NONQUEUED-COM-SPEC><DATA-ELEMENT-REF>/Demo/Data/Missing</DATA-ELEMENT-REF></NONQUEUED-COM-SPEC></PROVIDED-COM-SPECS>'))
    edit_demo_port(r,'Producer','Feedback',edit)
    m=analyze(r,o)
    assert not m['port_interface_recovered']
    assert 'unresolved data-element reference' in m['port_interface_issues'][0]['reason']
    with pytest.raises(Error):generate(o)

def test_unsupported_interface_type_diagnostic(sample):
    import xml.etree.ElementTree as ET
    r,o=sample
    def edit(tree,parent,port):
        tree.find('.//ELEMENTS').append(ET.fromstring('<CLIENT-SERVER-INTERFACE><SHORT-NAME>Service</SHORT-NAME></CLIENT-SERVER-INTERFACE>'))
        parent.append(ET.fromstring('<R-PORT-PROTOTYPE><SHORT-NAME>UnusedService</SHORT-NAME><REQUIRED-INTERFACE-TREF DEST="CLIENT-SERVER-INTERFACE">/Demo/Service</REQUIRED-INTERFACE-TREF></R-PORT-PROTOTYPE>'))
    edit_demo_port(r,'Producer','UnusedService',edit)
    m=analyze(r,o)
    assert not m['errors']
    assert m['port_interface_issues'][0]['reason']=='Unsupported interface type: CLIENT-SERVER-INTERFACE'
    generate(o)

def test_missing_interface_used_by_runnable_blocks(sample):
    import xml.etree.ElementTree as ET
    r,o=sample
    def edit(tree,parent,port):
        parent.append(ET.fromstring('<R-PORT-PROTOTYPE><SHORT-NAME>Unbound</SHORT-NAME></R-PORT-PROTOTYPE>'))
        runnable=next(e for e in tree.iter('RUNNABLE-ENTITY') if e.findtext('SYMBOL')=='Producer_Run')
        runnable.append(ET.fromstring('<DATA-RECEIVE-POINT-BY-ARGUMENTS><VARIABLE-ACCESS><AUTOSAR-VARIABLE-IREF><PORT-PROTOTYPE-REF>/Demo/Producer/Unbound</PORT-PROTOTYPE-REF><TARGET-DATA-PROTOTYPE-REF>/Demo/Data/Value</TARGET-DATA-PROTOTYPE-REF></AUTOSAR-VARIABLE-IREF></VARIABLE-ACCESS></DATA-RECEIVE-POINT-BY-ARGUMENTS>'))
    edit_demo_port(r,'Producer','Unbound',edit)
    m=analyze(r,o)
    assert any('uses unresolved/unsupported port' in x for x in m['errors'])
    with pytest.raises(Error):generate(o)

def test_dest_mismatch_blocks_connected_port(sample):
    r,o=sample
    edit_demo_port(r,'Producer','Feedback',lambda tree,parent,port:port.find('PROVIDED-INTERFACE-TREF').set('DEST','CLIENT-SERVER-INTERFACE'))
    m=analyze(r,o)
    assert 'DEST mismatch' in m['port_interface_issues'][0]['reason']
    with pytest.raises(Error):generate(o)
