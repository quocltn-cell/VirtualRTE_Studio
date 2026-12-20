from pathlib import Path
from collections import defaultdict
from decimal import Decimal
from .vfb_timing import collect_vfb_edges
from .port_interface import resolve_interface
import hashlib, json, re, xml.etree.ElementTree as ET

BASE={'boolean':'uint8_t','uint8':'uint8_t','uint16':'uint16_t','uint32':'uint32_t','uint64':'uint64_t','sint8':'int8_t','sint16':'int16_t','sint32':'int32_t','sint64':'int64_t','float32':'float','float64':'double'}
class Error(RuntimeError): pass

def txt(e,p): return (e.findtext(p) or '').strip()
def ref(e,p): return txt(e,p)
def leaf(s): return s.rsplit('/',1)[-1]
def name(e): return txt(e,'SHORT-NAME')

def arxml_definition(e):
    """Conservative structural equality: ignore formatting and generated UUIDs only.

    Child order, other attributes (including DEST), references and values matter.
    Tags have already been normalized by the ARXML reader.
    """
    return (e.tag, tuple(sorted((k,v) for k,v in e.attrib.items() if k!='UUID')),
            (e.text or '').strip(),
            tuple((arxml_definition(c),(c.tail or '').strip()) for c in e))
def fingerprint(root, extra=()):
    h=hashlib.sha256()
    files={p.resolve() for r in [root,*extra] if r for p in Path(r).rglob('*')}
    for p in sorted(files):
        if p.is_file() and p.suffix.lower() in {'.c','.h','.arxml'}:
            st=p.stat(); h.update(f'{p}:{st.st_size}:{st.st_mtime_ns}\n'.encode()); h.update(p.read_bytes())
    return h.hexdigest()
def ident(s): return re.sub(r'[^a-zA-Z0-9_]','_',s)
def dump(p,obj): Path(p).write_text(json.dumps(obj,indent=2,ensure_ascii=False),encoding='utf-8')
def code_text(p):
    s=Path(p).read_text(encoding='utf-8',errors='strict')
    return re.sub(r'/\*.*?\*/|//[^\n]*|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'',lambda m: ''.join('\n' if c=='\n' else ' ' for c in m.group()),s,flags=re.S)

def analyze(root, out, arxml=None, src=None, shared=None, top=None):
    if not root: raise Error('Select codegen folder')
    root=Path(root).resolve(); out=Path(out).resolve()
    if not root.is_dir(): raise Error('Invalid codegen folder')
    if out==root or root in out.parents or out in root.parents: raise Error('Output must be separate from codegen (not a parent or child)')
    ar=Path(arxml or root/'arxml').resolve(); sr=Path(src or root/'src').resolve()
    if not ar.is_dir():
        parents={p.parent for p in root.rglob('*.arxml')}; ar=next(iter(parents)) if len(parents)==1 else root
    if not sr.is_dir():
        candidates={p.parent for p in root.rglob('*_autosar_rtw') if p.is_dir() and list(p.glob('*.c'))}; sr=next(iter(candidates)) if len(candidates)==1 else root
        if sr==root: sr=next(iter({p.parent for p in root.rglob('*_autosar_rtw')}),root)
    su=Path(shared).resolve() if shared else next(iter(root.rglob('_sharedutils')),None)
    xmls=sorted(ar.rglob('*.arxml')); errors=[]; unv=[]; unsupported=[]
    if any(out==p or p in out.parents or out in p.parents for p in [ar,sr,su] if p): raise Error('Output must be separate from every input directory')
    if not xmls: raise Error('No ARXML found')
    objects={}; loc={}; paths={}; allxml=[]; duplicates=[]; vfb_fragments=[]; vfb_by_path=defaultdict(list); vfb_merges=[]
    def index(e,prefix,file):
        n=name(e); path=prefix+'/'+n if n else prefix
        if e.tag=='VFB-TIMING' and n:
            # Modular composition exports may repeat this timing container with
            # complementary or differently scoped EOCs. Keep each fragment out
            # of the global object index and interpret its constraints later.
            signature=arxml_definition(e)
            prior=vfb_by_path[path]
            for old_signature,old_file in prior:
                if old_signature==signature:
                    duplicates.append({'path':path,'tag':e.tag,'first_file':old_file,
                                       'duplicate_file':str(file)})
                    return False
            if prior:
                vfb_merges.append({'path':path,'tag':e.tag,'first_file':prior[0][1],
                                   'fragment_file':str(file)})
            prior.append((signature,str(file)))
            vfb_fragments.append((path,e,str(file)))
            return False
        if n:
            previous=objects.get(path)
            if previous is not None:
                if previous.tag!=e.tag:
                    reason=f'object type mismatch ({previous.tag} vs {e.tag})'
                elif e.tag=='AR-PACKAGE':
                    # Packages may be split across files; index every fragment's children.
                    reason=None
                elif arxml_definition(previous)==arxml_definition(e):
                    duplicates.append({'path':path,'tag':e.tag,'first_file':loc[path],
                                       'duplicate_file':str(file)})
                    return False  # prune the repeated subtree from subsequent XML scans
                else:
                    reason=f'different {e.tag} definitions'
                if reason is not None:
                    raise Error(f'Conflicting ARXML path {path}: {reason}\n'
                                f'First definition: {loc[path]}\n'
                                f'Second definition: {file}')
            else:
                objects[path]=e; loc[path]=str(file)
            paths[id(e)]=path
        for child in list(e):
            if not index(child,path,file): e.remove(child)
        return True
    for p in xmls:
        tree=ET.parse(p).getroot()
        for e in tree.iter(): e.tag=e.tag.split('}')[-1]
        allxml.append((tree,p)); index(tree,'',p)
    def resolve(r,tags=None):
        e=objects.get(r)
        if e is None or (tags and e.tag not in tags): raise Error(f'Unresolved ARXML reference: {r}')
        return e
    types={k:{'c_type':k,'base':k,'is_array':False,'is_struct':False,'size':None,'members':[]} for k in BASE}
    type_refs={}; interfaces={}; comps={}; atomic={}
    for p,e in objects.items():
        if e.tag=='SW-BASE-TYPE':
            n=name(e); native=txt(e,'NATIVE-DECLARATION');
            if n in BASE: type_refs[p]=n
            elif native in BASE: type_refs[p]=native
        elif e.tag=='IMPLEMENTATION-DATA-TYPE':
            n=name(e)
            if n in type_refs.values() and p not in type_refs and n not in BASE: raise Error('Duplicate datatype short name: '+n)
            type_refs[p]=n
    def typeref(r):
        if r not in type_refs: raise Error('Unsupported datatype reference: '+r)
        return type_refs[r]
    def subref(e): return txt(e,'.//IMPLEMENTATION-DATA-TYPE-REF') or txt(e,'.//TYPE-TREF') or txt(e,'.//BASE-TYPE-REF')
    for p,e in objects.items():
        if e.tag!='IMPLEMENTATION-DATA-TYPE': continue
        n=name(e); cat=txt(e,'CATEGORY'); d={'c_type':n,'is_array':False,'is_struct':False,'size':None,'members':[],'source':loc[p]}
        if cat in ('VALUE','TYPE_REFERENCE'): d['base']=typeref(subref(e))
        elif cat=='ARRAY':
            child=e.find('./SUB-ELEMENTS/IMPLEMENTATION-DATA-TYPE-ELEMENT'); child=child if child is not None else e
            d.update(is_array=True,size=int(txt(child,'.//ARRAY-SIZE')),base=typeref(subref(child)))
            if d['size']<=0: raise Error('Invalid array size '+n)
        elif cat=='STRUCTURE':
            d.update(is_struct=True,members=[{'name':name(c),'type':typeref(subref(c))} for c in e.findall('./SUB-ELEMENTS/IMPLEMENTATION-DATA-TYPE-ELEMENT')])
            if not d['members']: raise Error('Empty struct '+n)
        else: raise Error('Unsupported datatype category '+cat+' '+n)
        if n in BASE:
            if d.get('base')!=n: raise Error('Conflicting primitive '+n)
        else: types[n]=d
    for p,e in objects.items():
        if e.tag=='SENDER-RECEIVER-INTERFACE':
            interfaces[p]={name(v):typeref(txt(v,'TYPE-TREF')) for v in e.findall('./DATA-ELEMENTS/VARIABLE-DATA-PROTOTYPE')}
    def ports(e):
        d={}
        for v in e.findall('./PORTS/*'):
            path=paths.get(id(v),paths[id(e)]+'/'+name(v))
            if v.tag not in ('P-PORT-PROTOTYPE','R-PORT-PROTOTYPE'):
                raise Error(f'Unsupported port type {v.tag}: {path}\nARXML: {loc[paths[id(e)]]}')
            direction=v.tag[0]
            ir,elements,issue,inferred=resolve_interface(v,direction,interfaces,objects)
            d[name(v)]={'direction':direction,'interface':ir,'elements':elements,'ref':path,
                        'source':loc[path],'issue':issue,'interface_inferred':inferred}
        return d
    for p,e in objects.items():
        if e.tag=='APPLICATION-SW-COMPONENT-TYPE': atomic[p]={'type_name':name(e),'ports':ports(e),'xml':e,'source':loc[p]}
        if e.tag=='COMPOSITION-SW-COMPONENT-TYPE': comps[p]={'ports':ports(e),'xml':e,'children':{name(c):(txt(c,'TYPE-TREF'),paths[id(c)]) for c in e.findall('./COMPONENTS/SW-COMPONENT-PROTOTYPE')}}
    used={t for c in comps.values() for t,_ in c['children'].values()}; tops=sorted(set(comps)-used)
    if top: tops=[p for p in comps if p==top or leaf(p)==top]
    if len(tops)!=1: raise Error('Select exactly one top composition: '+str(tops))
    top=tops[0]; swcs={}; endpoints={}; graph=defaultdict(set); outgoing=defaultdict(set); composition_instances=defaultdict(list); prototype_chains={}; port_diagnostics=[]; inferred_ports=[]
    def connect(a,b,source):
        if a not in endpoints or b not in endpoints: raise Error('Connector endpoint missing '+str((a,b)))
        pa,pb=endpoints[a],endpoints[b]
        if pa['issue'] or pb['issue']:
            for ep,port in ((a,pa),(b,pb)):
                if port['issue']:
                    errors.append(f"Connected port has unresolved/unsupported interface: {ep[0] or '<top>'}.{ep[1]} | {port['ref']} | {port['issue']} | ARXML: {port['source']} | connector: {source}")
            return  # never create an RTE link through an unresolved endpoint
        if pa['interface']!=pb['interface']: raise Error(f"Connector interface mismatch {a} ({pa['interface']}) -> {b} ({pb['interface']}) | ARXML: {source}")
        graph[b].add(a); outgoing[a].add(b)
    def walk(t,path,ancestry,chain=()):
        if t in ancestry: raise Error('Recursive composition '+t)
        obj=atomic.get(t) or comps.get(t)
        if not obj: raise Error('Unknown component type '+t)
        for pn,p in obj['ports'].items():
            endpoints[path,pn]=p
            subject=(path or '<top>')+'.'+pn
            detail=f"{p['ref']} | ARXML: {p['source']}"
            if p['issue']:
                diagnostic={'category':'port interface','subject':subject,'reason':p['issue'],'detail':detail,
                            'swc':t,'port':pn,'port_ref':p['ref'],'interface':p['interface'],'source':p['source']}
                port_diagnostics.append(diagnostic); unv.append(diagnostic)
            elif p['interface_inferred']:
                inferred_ports.append({'subject':subject,'port_ref':p['ref'],'interface':p['interface'],'source':p['source']})
        if t in atomic:
            swcs[path]={k:v for k,v in obj.items() if k!='xml'}; swcs[path]['type_ref']=t; prototype_chains[path]=chain; return
        composition_instances[t].append(path)
        for ch,(ct,proto_ref) in obj['children'].items(): walk(ct,path+'/'+ch if path else ch,ancestry+[t],chain+(proto_ref,))
        def inner(e):
            ctx=txt(e,'CONTEXT-COMPONENT-REF'); ch=leaf(ctx)
            if ch not in obj['children'] or obj['children'][ch][1]!=ctx: raise Error('Invalid component context '+ctx)
            target=next((txt(e,k) for k in ('TARGET-P-PORT-REF','TARGET-R-PORT-REF','TARGET-PORT-REF') if txt(e,k)), '')
            ep=(path+'/'+ch if path else ch,leaf(target))
            if ep not in endpoints or endpoints[ep]['ref']!=target: raise Error('Invalid target port '+target)
            return ep
        for c in obj['xml'].findall('./CONNECTORS/*'):
            if c.tag=='ASSEMBLY-SW-CONNECTOR':
                a=inner(c.find('PROVIDER-IREF')); b=inner(c.find('REQUESTER-IREF'))
                if endpoints[a]['direction']!='P' or endpoints[b]['direction']!='R': raise Error('Invalid assembly directions')
                connect(a,b,loc[t])
            elif c.tag=='DELEGATION-SW-CONNECTOR':
                a=inner(c.find('INNER-PORT-IREF')); r=txt(c,'OUTER-PORT-REF'); b=(path,leaf(r))
                if b not in endpoints or endpoints[b]['ref']!=r or endpoints[a]['direction']!=endpoints[b]['direction']: raise Error('Invalid delegation '+r)
                connect(*( (b,a) if endpoints[a]['direction']=='R' else (a,b)),loc[t])
            else: raise Error('Unsupported connector '+c.tag)
    walk(top,'',[])
    out.mkdir(parents=True,exist_ok=True)
    dump(out/'port_diagnostics.json',{'issues':port_diagnostics,'recovered':inferred_ports,
                                      'connected_interface_errors':list(errors)})
    def provider(ep,seen=()):
        if ep in seen: raise Error('Connector cycle '+str(ep))
        p=endpoints[ep]
        if ep[0] in swcs and p['direction']=='P': return ep
        if ep[0]=='' and p['direction']=='R': return ('EXT_'+ep[1],ep[1])
        links=graph[ep]
        if len(links)>1: raise Error('Multiple providers '+str(ep))
        if not links: return None
        return provider(next(iter(links)),seen+(ep,))
    def consumers(ep,seen=()):
        if ep in seen: raise Error('Connector cycle '+str(ep))
        result=set()
        for nxt in outgoing[ep]:
            if nxt[0] in swcs and endpoints[nxt]['direction']=='R' or nxt[0]=='' and endpoints[nxt]['direction']=='P': result.add(nxt)
            else: result |= consumers(nxt,seen+(ep,))
        return result
    cells={}; mapping={}; external_inputs={}; external_outputs={}
    for ep,p in endpoints.items():
        if ep[0] not in swcs and ep[0]!='': continue
        if p['issue']: continue  # no fake cells for untyped ports
        direction=p['direction']; owner=provider(ep); sinks=consumers(ep) if (ep[0] in swcs and direction=='P' or ep[0]=='' and direction=='R') else set()
        if owner is None: owner=('UNV_'+ep[0]+'_'+ep[1],ep[1])
        for elem,ty in p['elements'].items():
            k=(*owner,elem); mapping[(*ep,elem)]=k
            if k not in cells: cells[k]={'owner':k[0],'port':k[1],'element':elem,'interface':p['interface'],'type':ty,'consumers':[],'external_input':owner[0].startswith('EXT_'),'external_output':False,'unverified':owner[0].startswith('UNV_'),'source':p['ref']}
            c=cells[k]
            if ep[0] in swcs and direction=='R': c['consumers'].append(list(ep))
            if ep[0]=='' and direction=='P': c['external_output']=True; external_outputs.setdefault(ep[1],[]).append(elem); c.setdefault('aliases',[]).append(ep[1])
            if ep[0]=='' and direction=='R': external_inputs.setdefault(ep[1],[]).append(elem)
            if (ep[0] in swcs and direction=='P' or ep[0]=='' and direction=='R') and not sinks: c['unverified']=True
    for c in cells.values():
        if c['unverified']: unv.append({'category':'port','subject':'.'.join((c['owner'],c['port'],c['element'])),'reason':'No verified provider or consumer','detail':c['source']})
    # Multiple instances require isolated application globals, not merely isolated RTE storage.
    bytype=defaultdict(list)
    for inst,s in swcs.items():
        if inst.startswith(('EXT_','UNV_')): errors.append('Reserved instance namespace '+inst)
        bytype[s['type_name']].append(inst)
    for t,instances in bytype.items():
        if len(instances)>1: errors.append('Multiple instances of '+t+' need isolated application state: '+str(instances))
    runnables=[]; signals=[]; cfiles=[]; headers=[]; calibration=[]; eoc=[]; calls_seen={}; counts=defaultdict(int)
    for inst,s in swcs.items():
        t=s['type_name']; obj=atomic[s['type_ref']]['xml']; dirs=[p for p in sr.rglob('*') if p.is_dir() and p.name==t+'_autosar_rtw'];
        if (sr/(t+'_autosar_rtw')).is_dir() and sr/(t+'_autosar_rtw') not in dirs: dirs.append(sr/(t+'_autosar_rtw'))
        if len(dirs)!=1: errors.append(f'{t}: expected one source folder, found {dirs}'); continue
        folder=dirs[0]; cs=sorted(folder.glob('*.c')); hs=sorted(folder.glob('*.h')); s.update(folder=str(folder),c_files=list(map(str,cs)),h_files=list(map(str,hs))); cfiles+=list(map(str,cs)); headers+=list(map(str,hs))
        defs={}; run_by_name={}; run_by_symbol={}
        for p in cs:
            code=code_text(p)
            for m in re.finditer(r'\bvoid\s+(\w+)\s*\(\s*void\s*\)\s*\{',code): defs[m[1]]=str(p)
            if p.name.endswith('_data.c'):
                for m in re.finditer(r'\bconst\s+(\w+)\s+(\w+)\s*(?:\[(.*?)\])?\s*=\s*([^;]+);',code,re.S): calibration.append({'type':m[1],'name':m[2],'value':m[4].strip(),'file':str(p)})
        for r in obj.findall('.//RUNNABLE-ENTITY'):
            rn=name(r); sym=txt(r,'SYMBOL'); rr={'instance':inst,'name':rn,'symbol':sym,'period_ms':None,'period_us':None,'is_init':False,'has_event':False,'eoc_index':None,'source':s['source'],'ref':paths[id(r)],'accesses':[]}
            for tag,kind in [('DATA-SEND-POINTS','Write'),('DATA-RECEIVE-POINT-BY-ARGUMENTS','Read'),('DATA-READ-ACCESSS','IRead'),('DATA-WRITE-ACCESSS','IWrite')]:
                for a in r.findall('./'+tag+'//AUTOSAR-VARIABLE-IREF'):
                    port=leaf(txt(a,'PORT-PROTOTYPE-REF')); el=leaf(txt(a,'TARGET-DATA-PROTOTYPE-REF')); rr['accesses'].append({'kind':kind,'port':port,'element':el})
                    pp=s['ports'].get(port)
                    if pp and pp['issue']:
                        errors.append(f"Runnable {inst}:{rn} uses unresolved/unsupported port {pp['ref']} | {pp['issue']} | ARXML: {pp['source']}")
            for ev in obj.findall('.//EVENTS/*'):
                if txt(ev,'START-ON-EVENT-REF')!=rr['ref']: continue
                rr['has_event']=True
                if ev.tag=='INIT-EVENT': rr['is_init']=True
                elif ev.tag=='TIMING-EVENT':
                    us=Decimal(txt(ev,'PERIOD'))*1000000
                    if us<=0 or us!=int(us) or rr['period_us'] is not None: errors.append('Unsupported timing event '+rn)
                    else: rr['period_us']=int(us); rr['period_ms']=float(us/1000)
                else: errors.append('Unsupported event '+ev.tag+' '+rn)
            if rr['is_init'] and rr['period_us']: errors.append('Init and periodic on same runnable '+rn)
            if not rr['has_event']: unv.append({'category':'runnable','subject':inst+':'+rn,'reason':'No event','detail':s['source']})
            elif sym not in defs: errors.append('Runnable definition missing '+sym)
            runnables.append(rr); run_by_name[rn]=rr; run_by_symbol[sym]=rr
        for tree,p in allxml:
            for con in tree.findall('.//EXECUTION-ORDER-CONSTRAINT'):
                refs=[x.text.strip() for x in con.findall('.//EOC-EXECUTABLE-ENTITY-REF') if x.text]; succ=[x.text.strip() for x in con.findall('.//SUCCESSOR-REF') if x.text]
                known={r['ref']:r['name'] for r in run_by_name.values()}
                for a,b in zip(refs,refs[1:]):
                    if a in known and b in known: eoc.append([inst+':'+known[a],inst+':'+known[b]])
                if len(refs)==1:
                    for b in succ:
                        if refs[0] in known and b in known: eoc.append([inst+':'+known[refs[0]],inst+':'+known[b]])
        for p in cs+hs:
            code=code_text(p)
            for m in re.finditer(r'\b(Rte_(\w+?)(?:_\w+)?)\s*\(',code):
                call=m[1]; kind=call.split('_')[1]; line=code.count('\n',0,m.start())+1
                if kind not in ('Read','Write','IRead'): unsupported.append({'symbol':call,'file':str(p),'line':line}); continue
                counts[kind]+=1; start=m.end(); depth=1; i=start
                while i<len(code) and depth:
                    depth+=(code[i]=='(')-(code[i]==')'); i+=1
                arg=code[start:i-1].strip(); shape='none' if not arg else 'ptr' if arg.startswith('&') else 'value'; tail=call[len('Rte_'+kind+'_'):]; rr=None
                if kind=='IRead':
                    for rn in sorted(run_by_name,key=len,reverse=True):
                        if tail.startswith(rn+'_'): rr=rn; tail=tail[len(rn)+1:]; break
                    if rr is None: errors.append('IRead runnable unresolved '+call); continue
                match=None
                for port in sorted(s['ports'],key=len,reverse=True):
                    if tail.startswith(port+'_') and tail[len(port)+1:] in s['ports'][port]['elements']:
                        match=(port,tail[len(port)+1:]); break
                if not match:
                    issues=[pp for port,pp in s['ports'].items() if tail.startswith(port+'_') and pp['issue']]
                    detail='; '.join(f"{pp['ref']} | {pp['issue']} | ARXML: {pp['source']}" for pp in issues)
                    errors.append(f'Unresolved RTE {call} {p}:{line}'+(' | '+detail if detail else ''))
                    unv.append({'category':'RTE','subject':call,'reason':detail or 'No ARXML port/element','detail':f'{p}:{line}'})
                    continue
                port,el=match; pp=s['ports'][port]; k=mapping[inst,port,el]; c=cells[k]
                if shape!={'Read':'ptr','Write':'value','IRead':'none'}[kind] or pp['direction']!=('P' if kind=='Write' else 'R'): errors.append('RTE shape/direction mismatch '+call); continue
                if rr is None:
                    prev=list(re.finditer(r'\bvoid\s+(\w+)\s*\(\s*void\s*\)\s*\{',code[:m.start()])); rr=run_by_symbol.get(prev[-1][1],{}).get('name') if prev else None
                key=(inst,call); d={'symbol':'Rte_'+kind+'_'+ident(inst)+'_'+call[len('Rte_'+kind+'_'):],'kind':kind,'call_name':call,'instance':inst,'port':port,'element':el,'cell_owner':k[0],'provider_port':k[1],'type_name':pp['elements'][el],'runnable':rr,'arg_shape':shape,'file':str(p),'line':line,'argument':arg}
                if key in calls_seen:
                    if calls_seen[key]['arg_shape']!=shape: errors.append('Inconsistent call '+call)
                else: signals.append(d); calls_seen[key]=d
                if c['unverified']: errors.append('RTE depends on unverified cell '+call)
    for inst,s in swcs.items():
        for p in s.get('c_files',[])+s.get('h_files',[]):
            s.setdefault('includes',{})[p]=re.findall(r'^\s*#\s*include\s*"([^"]+)"',Path(p).read_text(encoding='utf-8'),re.M)
    vfb_edges,vfb_warnings,vfb_errors=collect_vfb_edges(vfb_fragments,composition_instances,prototype_chains,runnables)
    eoc.extend(vfb_edges); unv.extend(vfb_warnings); errors.extend(vfb_errors)
    if su and su.is_dir(): cfiles+=list(map(str,sorted(su.rglob('*.c'))))
    if not swcs or not cfiles: errors.append('No application sources')
    extras=set(map(str,sr.rglob('*.c')))-set(cfiles)
    if extras: errors.append('Unmapped C sources: '+str(sorted(extras)))
    m={'version':1,'codegen_root':str(root),'arxml_dir':str(ar),'src_dir':str(sr),'shared_util_dir':str(su) if su else None,'fingerprint':fingerprint(root,[ar,sr,su]),'top':top,'swcs':swcs,'runnables':runnables,'signals':signals,'cells':list(cells.values()),'external_inputs':external_inputs,'external_outputs':external_outputs,'type_map':types,'periods_ms':sorted({r['period_ms'] for r in runnables if r['period_ms']}),'unverified':unv,'arxml_duplicates':duplicates,'arxml_vfb_fragments':vfb_merges,'port_interface_issues':port_diagnostics,'port_interface_recovered':inferred_ports,'vfb_eoc_edges':vfb_edges,'unsupported_rte':unsupported,'errors':sorted(set(errors)),'eoc':[list(edge) for edge in dict.fromkeys(map(tuple,eoc))],'c_files':sorted(set(cfiles)),'calibration':calibration,'stats':{'port_interface_issues':len(port_diagnostics),'port_interface_recovered':len(inferred_ports),'arxml_duplicates':len(duplicates),'vfb_timing_fragments':len(vfb_fragments),'vfb_eoc_edges':len(vfb_edges),'swcs':len(swcs),'types':len(bytype),'cells':len(cells),'runnables':len(runnables),'rte_calls':dict(counts),'interfaces':len(interfaces),'calibrations':len(calibration)}}
    out.mkdir(parents=True,exist_ok=True); dump(out/'manifest.json',m); return m
