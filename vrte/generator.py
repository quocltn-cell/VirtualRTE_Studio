from pathlib import Path
from collections import defaultdict
from math import gcd
from functools import reduce
import json, re, subprocess, shutil, os, difflib
from .analyzer import Error, BASE, ident, fingerprint, dump
from .process import external_popen

def load(out): return json.loads((Path(out)/'manifest.json').read_text(encoding='utf-8'))
def validate(m):
    if fingerprint(Path(m['codegen_root']),[m['arxml_dir'],m['src_dir'],m['shared_util_dir']])!=m['fingerprint']: raise Error('Codegen changed: Analyze → Generate → Build clean')
    if m['unsupported_rte']: raise Error('Unsupported RTE: '+str(m['unsupported_rte'][:10]))
    if m['errors']: raise Error('\n'.join(m['errors']))
def schedule(m, config):
    rr={r['instance']+':'+r['name']:r for r in m['runnables'] if r['has_event']}; init=[k for k,r in rr.items() if r['is_init']]; periodic=[k for k,r in rr.items() if r['period_us']]
    if not periodic: raise Error('No periodic runnable')
    # EOC takes priority. Only add data-flow edges when they do not introduce a cycle.
    edges={tuple(x) for x in m['eoc'] if all(y in periodic for y in x)}; warnings=[]
    def topo(nodes,es):
        pending=list(nodes); result=[]
        while pending:
            ready=next((n for n in pending if not any(b==n and a in pending for a,b in es)),None)
            if ready is None: return None
            result.append(ready); pending.remove(ready)
        return result
    if topo(periodic,edges) is None: raise Error('Cyclic EOC constraints')
    writers=defaultdict(set); readers=defaultdict(set)
    signalmap={(s['instance'],s['port'],s['element'],s['kind']):s for s in m['signals']}
    for k,r in rr.items():
        if k not in periodic: continue
        for a in r['accesses']:
            s=signalmap.get((r['instance'],a['port'],a['element'],a['kind']))
            if s:
                cell=(s['cell_owner'],s['provider_port'],s['element']); (writers if a['kind']=='Write' else readers)[cell].add(k)
    for s in m['signals']:
        k=s['instance']+':'+str(s['runnable']); cell=(s['cell_owner'],s['provider_port'],s['element'])
        if k in periodic: (writers if s['kind']=='Write' else readers)[cell].add(k)
    for cell in sorted(writers.keys() & readers.keys()):
        for a in sorted(writers[cell]):
            for b in sorted(readers[cell]):
                if a==b or rr[a]['instance']==rr[b]['instance']: continue
                trial=edges|{(a,b)}
                if topo(periodic,trial) is None: warnings.append(f'Derived cycle: omitted {a} -> {b}; configure vehicle order')
                else: edges=trial
    periodic=topo(periodic,edges)
    def override(nodes,key):
        chosen=[]
        for n in config.get(key,[]):
            matches=[x for x in nodes if x==n or x.rsplit(':',1)[-1]==n]
            if len(matches)!=1: raise Error(f'Unknown/ambiguous runnable {n}; suggestions {difflib.get_close_matches(n,nodes)}')
            if matches[0] in chosen: raise Error('Duplicate runnable '+n)
            chosen.append(matches[0])
        if config.get('strict') and len(chosen)!=len(nodes): raise Error('Strict schedule incomplete: '+key)
        return chosen+[x for x in nodes if x not in chosen]
    init=override(init,'init_order'); periodic=override(periodic,'periodic_order')
    for a,b in m['eoc']:
        if a in periodic and b in periodic and periodic.index(a)>periodic.index(b): warnings.append('Configured order contradicts EOC: '+a+' -> '+b)
    return rr,init,periodic,reduce(gcd,[rr[k]['period_us'] for k in periodic]),warnings

def generate(out):
    out=Path(out).resolve(); m=load(out); validate(m)
    conf=out/'config/schedule.json'; conf.parent.mkdir(exist_ok=True)
    if not conf.exists(): dump(conf,{'version':1,'strict':False,'init_order':[],'periodic_order':[]})
    rr,init,periodic,tick,warnings=schedule(m,json.loads(conf.read_text()))
    g=out/'generated'; g.mkdir(exist_ok=True)
    def write(n,s): (g/n).write_text(s,encoding='utf-8')
    def header(n,s): guard=ident(n).upper(); write(n,f'#ifndef {guard}\n#define {guard}\n{s}\n#endif\n')
    header('Platform_Types.h','#include <stdint.h>\n#include <stddef.h>\n'+ '\n'.join(f'typedef {v} {k};' for k,v in BASE.items())+'\n#define TRUE 1\n#define FALSE 0\n#define NULL_PTR ((void*)0)')
    header('Std_Types.h','#include "Platform_Types.h"\ntypedef uint8 Std_ReturnType;\n#define E_OK 0\n#define E_NOT_OK 1\n#define STD_ON 1\n#define STD_OFF 0\n#define STD_HIGH 1\n#define STD_LOW 0\n#define STD_ACTIVE 1\n#define STD_IDLE 0')
    header('Compiler.h','#define FUNC(t,m) t\n#define VAR(t,m) t\n#define CONST(t,m) const t\n#define P2VAR(t,m,p) t *\n#define P2CONST(t,m,p) const t *\n#define CONSTP2VAR(t,m,p) t * const\n#define CONSTP2CONST(t,m,p) const t * const\n#define P2FUNC(t,p,n) t (*n)\n#define FUNC_P2VAR(t,p,m) t *\n#define FUNC_P2CONST(t,p,m) const t *\n#define AUTOMATIC\n#define TYPEDEF\n#define STATIC static\n#define INLINE inline\n#define LOCAL_INLINE static inline')
    header('Compiler_Cfg.h','/* PC memory classes are ignored */')
    types=m['type_map']; done=set(BASE); pending=[n for n in types if n not in done]; decl=[]
    while pending:
        progress=False
        for n in pending[:]:
            d=types[n]; deps=[x['type'] for x in d['members']] if d['is_struct'] else [d.get('base')]
            if not set(deps)<=done: continue
            if d['is_struct']: decl.append('typedef struct { '+ ' '.join(f"{x['type']} {x['name']};" for x in d['members'])+' } '+n+';')
            elif d['is_array']: decl.append(f"typedef {d['base']} {n}[{d['size']}];")
            else: decl.append(f"typedef {d['base']} {n};")
            done.add(n); pending.remove(n); progress=True
        if not progress: raise Error('Cyclic/unknown types '+str(pending))
    header('Rte_Type.h','#include "Std_Types.h"\n'+'\n'.join(decl))
    def base(t):
        d=types[t]
        if d['is_struct'] or d['is_array']: return None
        return t if t in BASE else base(d['base'])
    def key(c): return (c['owner'],c['port'],c['element'])
    cells={key(c):c for c in m['cells']}; ids={k:'cell_'+ident('__'.join(k)) for k in cells}
    if len(set(ids.values()))!=len(ids): raise Error('Sanitized cell collision')
    if len({s['symbol'] for s in m['signals']})!=len(m['signals']): raise Error('Sanitized RTE symbol collision')
    indices={k:i for i,k in enumerate(cells)}; rows=[]; storage=[]; setters=[]; getters=[]
    for k,c in cells.items():
        t=c['type']; n=ids[k]; b=base(t); i=indices[k]; flags=int(c['external_input'])+2*int(c['external_output'])+4*int(c['unverified']); storage.append(f'static {t} {n};')
        rows.append('{'+','.join([*(json.dumps(x) for x in k),json.dumps(t),f'&{n}',f'sizeof({n})',str(flags),'0'])+'}')
        if b:
            if b.startswith('float'):
                limit='FLT_MAX' if b=='float32' else 'DBL_MAX'; check=f'if(!isfinite(v)||v > {limit} || v < -{limit}) return 0;'; parse='double v=strtod(text,&end);'
                fmt=f'snprintf(buf,len,"%.17g",(double){n});'
            elif b=='boolean':
                parse='long long v; if(!strcmp(text,"True")||!strcmp(text,"true")) {v=1;end=(char*)text+strlen(text);} else if(!strcmp(text,"False")||!strcmp(text,"false")) {v=0;end=(char*)text+strlen(text);} else v=strtoll(text,&end,10);'; check='if(v<0||v>1) return 0;'; fmt=f'snprintf(buf,len,"%u",(unsigned){n});'
            elif b.startswith('uint'):
                bits=b[4:]; parse='unsigned long long v=strtoull(text,&end,10);'; check=f'if(text[0]==\'-\'||v>UINT{bits}_MAX) return 0;'; fmt=f'snprintf(buf,len,"%llu",(unsigned long long){n});'
            else:
                bits=b[4:]; parse='long long v=strtoll(text,&end,10);'; check=f'if(v<INT{bits}_MIN||v>INT{bits}_MAX) return 0;'; fmt=f'snprintf(buf,len,"%lld",(long long){n});'
            setters.append(f'case {i}: {{ char *end; errno=0; {parse} if(errno||end==text||*end) return 0; {check} {n}=({t})v; return 1; }}')
            getters.append(f'case {i}: {fmt} return 1;')
    header('Rte.h','''#include "Rte_Type.h"
#define EXTERNAL_INPUT 1
#define EXTERNAL_OUTPUT 2
#define UNVERIFIED 4
typedef struct { const char *owner,*port,*element,*type; void *storage; size_t size; unsigned flags,overridden; } Cell;
void Rte_Reset(void);
Cell *Rte_FindCell(const char*,const char*,const char*);
Cell *Rte_FirstCell(void); Cell *Rte_NextCell(Cell*); size_t Rte_CellCount(void);
int Rte_GetCellValue(Cell*,char*,size_t); int Rte_SetCellValue(Cell*,const char*); int Rte_ForceCell(Cell*,const char*); int Rte_ReleaseOverride(Cell*); int Rte_IsOverridden(Cell*);
''')
    cbody=['#include "Rte.h"','#include <stdio.h>','#include <stdlib.h>','#include <string.h>','#include <errno.h>','#include <float.h>','#include <math.h>',*storage,'static Cell table[]={'+',\n'.join(rows)+'};',f'#define N {len(rows)}', '''size_t Rte_CellCount(void){return N;}
Cell *Rte_FirstCell(void){return N?table:NULL;}
Cell *Rte_NextCell(Cell*c){return c && c+1<table+N?c+1:NULL;}
Cell *Rte_FindCell(const char*a,const char*b,const char*d){size_t i;for(i=0;i<N;i++)if(!strcmp(a,table[i].owner)&&!strcmp(b,table[i].port)&&!strcmp(d,table[i].element))return table+i;return NULL;}
void Rte_Reset(void){size_t i;for(i=0;i<N;i++){memset(table[i].storage,0,table[i].size);table[i].overridden=0;}}
int Rte_GetCellValue(Cell*c,char*buf,size_t len){if(!c||(c->flags&4))return 0;switch(c-table){''',*getters,'''default:return 0;}}
static int put(Cell*c,const char*text){if(!c||(c->flags&4))return 0;switch(c-table){''',*setters,'''default:return 0;}}
int Rte_SetCellValue(Cell*c,const char*t){return c&&!c->overridden&&put(c,t);}
int Rte_ForceCell(Cell*c,const char*t){if(!put(c,t))return 0;c->overridden=1;return 1;}
int Rte_ReleaseOverride(Cell*c){if(!c||(c->flags&4))return 0;c->overridden=0;return 1;}
int Rte_IsOverridden(Cell*c){return c&&c->overridden;}
''']; protos=defaultdict(list); snaps=defaultdict(list)
    for s in m['signals']:
        k=(s['cell_owner'],s['provider_port'],s['element']); t=s['type_name']; f=s['symbol']; n=ids[k]; i=indices[k]
        if not base(t): raise Error('Non-scalar RTE call unsupported: '+f)
        if s['kind']=='Read': sig=f'Std_ReturnType {f}({t} *value)'; body=f'if(!value)return E_NOT_OK; *value={n};return E_OK;'
        elif s['kind']=='Write': sig=f'Std_ReturnType {f}({t} value)'; body=f'if(!table[{i}].overridden){n}=value;return E_OK;'
        else:
            sig=f'{t} {f}(void)'; snap='snap_'+f; cbody.append(f'static {t} {snap};'); body=f'return {snap};'; snaps[s['instance']+':'+s['runnable']].append(f'{snap}={n};')
        protos[s['instance']].extend([sig+';',f"#define {s['call_name']} {f}"]); cbody.append(sig+'{'+body+'}')
    snap_names={}
    for k,ss in snaps.items():
        sn='Snapshot_'+ident(k); snap_names[k]=sn; cbody.append('void '+sn+'(void){'+''.join(ss)+'}')
    if len(set(snap_names.values()))!=len(snap_names): raise Error('Snapshot name collision')
    write('Rte.c','\n'.join(cbody))
    for inst,s in m['swcs'].items():
        t=s['type_name']; header('Rte_'+t+'.h','#include "Rte_Type.h"\n#include "Compiler.h"\n'+'\n'.join(protos[inst])); write(t+'_MemMap.h','/* No memory sections on PC. Intentionally no include guard. */\n')
        for incs in s.get('includes',{}).values():
            for inc in incs:
                if inc.endswith('_MemMap.h') and Path(inc).name==inc: write(inc,'/* PC memory map */\n')
    header('Sched.h',f'#include <stdint.h>\n#define TICK_US {tick}ULL\nvoid Sched_Reset(void); void Sched_Start(void); void Sched_Tick(void); uint64_t Sched_Time(void);')
    symbols=[rr[k]['symbol'] for k in init+periodic]
    if len(set(symbols))!=len(symbols): raise Error('Duplicate application runnable C symbols')
    def invoke(k): return (snap_names[k]+'();' if k in snap_names else '')+rr[k]['symbol']+'();'
    write('Sched.c','#include "Sched.h"\n#include "Rte.h"\n'+'\n'.join('extern void '+s+'(void);' for s in symbols+list(snap_names.values()))+'\nstatic uint64_t now;static int started;\nstatic void sample(void){\n'+'\n'.join(f'if(now%{rr[k]["period_us"]}ULL==0){{{invoke(k)}}}' for k in periodic)+'\n}\nvoid Sched_Reset(void){Rte_Reset();now=0;started=0;'+''.join(invoke(k) for k in init)+'}\nvoid Sched_Start(void){if(!started){started=1;sample();}}\nvoid Sched_Tick(void){if(!started){Sched_Start();return;}now+=TICK_US;sample();}\nuint64_t Sched_Time(void){return now;}')
    shutil.copyfile(Path(__file__).with_name('Harness.c'),g/'Harness.c')
    includes=sorted({s['folder'] for s in m['swcs'].values()}|{str(g)}|({m['shared_util_dir']} if m['shared_util_dir'] else set()))
    q=lambda p:'"'+str(p).replace('\\','/')+'"'
    write('CMakeLists.txt','cmake_minimum_required(VERSION 3.16)\nproject(VCU_Test C)\nset(CMAKE_C_STANDARD 99)\nset(CMAKE_RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/bin")\nadd_executable(VCU_Test\n'+'\n'.join(q(p) for p in m['c_files']+[str(g/x) for x in ['Rte.c','Sched.c','Harness.c']])+'\n)\ntarget_include_directories(VCU_Test PRIVATE\n'+'\n'.join(q(p) for p in includes)+'\n)\nif(NOT MSVC)\n target_link_libraries(VCU_Test PRIVATE m)\nendif()\n')
    dump(out/'schedule_resolved.json',{'tick_us':tick,'init_order':init,'periodic_order':periodic,'warnings':warnings,'order':'derived/configured; not validated against vehicle'})
    dump(out/'generation.json',{'fingerprint':m['fingerprint'],'schedule':conf.read_text()}); return warnings

def build(out,clean=True,log=print,config='Debug'):
    out=Path(out).resolve(); m=load(out); validate(m); g=out/'generated'; b=out/'build'; meta=json.loads((out/'generation.json').read_text())
    if meta['fingerprint']!=m['fingerprint'] or meta['schedule']!=(out/'config/schedule.json').read_text(): raise Error('Generate again before building')
    (out/'build_info.json').unlink(missing_ok=True)
    if clean and b.exists(): shutil.rmtree(b)
    cmake=shutil.which('cmake')
    if not cmake and os.name=='nt':
        for root in [os.environ.get('ProgramFiles',''),os.environ.get('ProgramFiles(x86)','')]:
            for p in Path(root,'Microsoft Visual Studio').glob('*/*/Common7/IDE/CommonExtensions/Microsoft/CMake/CMake/bin/cmake.exe'): cmake=str(p); break
    if not cmake: raise Error('Install CMake and a C compiler (Visual Studio C++ Desktop workload recommended).')
    for cmd in [[cmake,'-S',str(g),'-B',str(b),'-DCMAKE_BUILD_TYPE='+config],[cmake,'--build',str(b),'--config',config,'--parallel']]:
        log(' '.join(cmd)); p=external_popen(cmd,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,errors='replace')
        for line in p.stdout: log(line.rstrip())
        if p.wait(): raise Error('CMake failed; see build log')
    matches=list((b/'bin').rglob('VCU_Test.exe' if os.name=='nt' else 'VCU_Test'))
    if len(matches)!=1: raise Error('Executable missing or ambiguous')
    dump(out/'build_info.json',{'fingerprint':m['fingerprint'],'exe':str(matches[0]),'generation':meta}); return matches[0]
