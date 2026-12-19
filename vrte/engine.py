from pathlib import Path
from collections import defaultdict
from decimal import Decimal
import json, re, math, subprocess, csv, tempfile, os, time
from .process import external_popen
from .analyzer import Error, dump
from .generator import load, validate

def parameters(path):
    if not path:return {}
    text=Path(path).read_text(encoding='utf-8-sig'); out={}
    for m in re.finditer(r'^\s*(\w+)\.Value\s*=\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*;',text,re.M): out[m[1]]=float(m[2]) if any(c in m[2] for c in '.eE') else int(m[2])
    return out

def val(x,p):
    if isinstance(x,bool):return int(x)
    if isinstance(x,(int,float)) and math.isfinite(x):return x
    s=str(x).strip()
    if s.lower() in ('true','false'):return int(s.lower()=='true')
    if s in p:return p[s]
    try:
        d=Decimal(s)
        if not d.is_finite():raise ValueError()
        return int(d) if d==d.to_integral_value() else float(d)
    except Exception:raise Error('Unknown value: '+s)

def resolve(m,signal,bus=None):
    matches=[]
    for c in m['cells']:
        full='.'.join(c[k] for k in ('owner','port','element'))
        ports={c['port']}|{x[1] for x in c['consumers']}|set(c.get('aliases',[]))
        # Outer composition port aliases are not assumed from element names.
        if signal==full or signal==c['element'] and (not bus or bus in ports):matches.append(c)
    if len(matches)!=1:raise Error(f'Signal unknown/ambiguous: {bus or ""}.{signal} ({len(matches)} matches)')
    c=matches[0]
    if c['unverified']:raise Error('Unverified signal: '+signal)
    return '.'.join(c[k] for k in ('owner','port','element'))

def workbook_rows(files):
    from openpyxl import load_workbook
    for f in files:
        wb=load_workbook(f,read_only=True,data_only=True)
        try:
            for ws in wb:
                rows=iter(ws.values); head=next(rows,()); norm=lambda x:re.sub(r'[^a-z0-9]','',str(x or '').lower())
                cols={norm(v):i for i,v in enumerate(head)}
                aliases=[('testcasename','testcase'),('timems','time'),('type',),('bus',),('signal','elementnames','elementname'),('value',),('description',)]
                ix=[next((cols[k] for k in a if k in cols),None) for a in aliases]
                if any(i is None for i in ix[:6]):raise Error(f'{f}/{ws.title}: invalid Excel headers')
                yield str(f),ws.title,[(n,[r[i] if i is not None and i<len(r) else None for i in ix]) for n,r in enumerate(rows,2) if any(v is not None for v in r)]
        finally:wb.close()

def import_excel(m,files,commons=(),param=None):
    p=parameters(param); macros={}; cases=[]; seen=set()
    def groups(files):
        for f,s,rows in workbook_rows(files):
            current=None; data=[]
            for n,r in rows:
                nm=str(r[0] or '').strip(); where=f'{f}/{s}:{n}'
                if nm.lower()=='end':
                    if current is None:raise Error('Unexpected End '+where)
                    yield current,data; current=None; data=[];continue
                if nm:
                    if current is not None:raise Error('Missing End before '+where)
                    current=nm
                if current is None:raise Error('Data outside testcase '+where)
                if r[2] or r[1] is not None:data.append((where,r))
            if current is not None:raise Error('Missing End: '+current)
    for n,rows in groups(commons):
        if n in macros:raise Error('Duplicate macro '+n)
        macros[n]=rows
    def expand(rows,stack=()):
        for where,r in rows:
            kind=str(r[2] or '').strip().upper()
            if kind=='FUNC':
                macro=str(r[3] or '').strip()
                if macro not in macros or macro in stack:raise Error('Missing/recursive macro '+macro+' '+where)
                if r[1] not in (None,0,'0'):yield where,[None,r[1],'',None,None,None,None]
                yield from expand(macros[macro],stack+(macro,))
            else:yield where,r
    for n,rows in groups(files):
        if n in seen:raise Error('Duplicate testcase '+n)
        seen.add(n); t=Decimal(0); seq=[]; ex=[]
        for where,r in expand(rows):
            try:
                delta=Decimal(str(r[1] or 0))
                if not delta.is_finite() or delta<0:raise Error('Invalid delta')
                t+=delta; kind=str(r[2] or '').strip().upper()
                if not kind:continue
                if kind not in ('I','O'):raise Error('Unknown type '+kind)
                item={'time_ms':float(t),'signal':resolve(m,str(r[4] or '').strip(),str(r[3] or '').strip()),'value':val(r[5],p),'source':where}
                (seq if kind=='I' else ex).append(item)
            except Exception as e:raise Error(f'{where}: {e}') from e
        if not ex:raise Error('No expectations: '+n)
        cases.append({'test_id':n,'description':'','initial_conditions':{},'sequence':seq,'expectations':ex,'watch':[],'simulation_duration_ms':float(t),'tolerance':0.0,'relative_tolerance':0.0})
    return cases

def timeline(m,test,tick_us):
    def tick(x):
        v=Decimal(str(x))*1000/Decimal(tick_us)
        if not v.is_finite() or v<0 or v!=int(v):raise Error(f'Time {x} ms not aligned to tick {tick_us/1000} ms')
        return int(v)
    def cmd(k,s,v=None):return k+' '+resolve(m,s).replace('.',' ')+((' '+str(val(v,{}))) if v is not None else '')
    horizon=tick(test['simulation_duration_ms']); injections=defaultdict(list); expects=defaultdict(list)
    init=test.get('initial_conditions',{})
    if isinstance(init,list):init={i['signal']:i['value'] for i in init}
    for s,v in init.items():injections[0].append(cmd('set',s,v))
    for e in test.get('sequence',[]):injections[tick(e['time_ms'])].append(cmd('set',e['signal'],e['value']))
    for e in test.get('expectations',[]):expects[tick(e['time_ms'])].append((cmd('get',e['signal']),{**e,'signal':resolve(m,e['signal']),'value':val(e['value'],{})}))
    if not expects:raise Error('No expectations')
    if max([0,*injections,*expects])>horizon:raise Error('Test event beyond duration')
    yield 'reset',None
    for i in range(horizon+1):
        # Set before executing the sample at this tick; t=0 is explicit.
        for c in injections[i]:yield c,None
        yield ('start' if i==0 else 'tick'),None
        for c,e in expects[i]:yield c,e

def executable(out):
    out=Path(out);m=load(out);validate(m); info=json.loads((out/'build_info.json').read_text()); gen=json.loads((out/'generation.json').read_text())
    if info['fingerprint']!=m['fingerprint'] or info['generation']!=gen or gen['schedule']!=(out/'config/schedule.json').read_text():raise Error('Build is stale')
    exe=Path(info['exe'])
    if not exe.is_file():raise Error('Executable missing')
    return exe,m,json.loads((out/'schedule_resolved.json').read_text())['tick_us']

class Session:
    def __init__(self,exe,cwd=None):self.p=external_popen([str(exe)],cwd=cwd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,bufsize=1)
    def command(self,c):
        if '\n' in c or '\r' in c:raise Error('Invalid command')
        if self.p.poll() is not None:raise Error('Executable stopped')
        self.p.stdin.write(c+'\n');self.p.stdin.flush();r=self.p.stdout.readline().strip()
        if r!='OK' and not r.startswith('OK '):raise Error(c+': '+(r or 'No reply'))
        return r[3:] if len(r)>2 else ''
    def close(self):
        try:self.command('quit');self.p.wait(timeout=2)
        except Exception:self.p.kill();self.p.wait()
    def __enter__(self):return self
    def __exit__(self,*exc):self.close()

def debug_script(out,test,path):
    exe,m,tick=executable(out); lines=[]; t=-tick
    for cmd,e in timeline(m,test,tick):
        if cmd=='start' or cmd=='tick':t+=tick
        lines.append(f'# t={max(t,0)/1000:g} ms' if cmd in ('start','tick') else '# event')
        lines.append(cmd)
    Path(path).write_text('\n'.join(lines+['quit'])+'\n');return path

def run_test(out,test,record=True):
    out=Path(out).resolve();exe,m,tick=executable(out); testid=test['test_id']; slug=re.sub(r'[^a-zA-Z0-9_-]','_',testid)[:100]; import hashlib
    slug+='_'+hashlib.sha256(testid.encode()).hexdigest()[:8]; folder=out/'results';folder.mkdir(exist_ok=True); tr=folder/(slug+'.csv'); script=folder/(slug+'.txt'); debug_script(out,test,script)
    watch=list(dict.fromkeys(resolve(m,s) for s in test.get('watch',[])+[e['signal'] for e in test.get('sequence',[])+test.get('expectations',[])]+(list(test.get('initial_conditions',{})) if isinstance(test.get('initial_conditions',{}),dict) else [e['signal'] for e in test['initial_conditions']])))
    checks=[]; start=time.monotonic(); abs_tol=float(test.get('tolerance',0)); rel=float(test.get('relative_tolerance',0));
    if min(abs_tol,rel)<0 or not all(math.isfinite(x) for x in (abs_tol,rel)):raise Error('Invalid tolerance')
    # New process per testcase: resets application globals even when no init clears them.
    with Session(exe,cwd=folder) as session:
        if record:
            for s in watch:session.command('watch '+s.replace('.',' '))
            session.command('trace '+tr.name)
        for cmd,e in timeline(m,test,tick):
            actual=session.command(cmd)
            if e is not None:
                expected=e['value']
                try:
                    a,b=Decimal(actual),Decimal(str(expected)); limit=max(Decimal(str(abs_tol)),Decimal(str(rel))*abs(b)); passed=a.is_finite() and b.is_finite() and abs(a-b)<=limit
                except Exception:passed=actual==str(expected)
                checks.append({**e,'actual':actual,'passed':passed})
    result={'test_id':testid,'status':'PASS' if all(c['passed'] for c in checks) else 'FAIL','checks':checks,'trace':str(tr) if record else None,'debug_script':str(script),'elapsed_s':round(time.monotonic()-start,3),'watched':watch}
    dump(folder/(slug+'.json'),result);return result

def report(out,results):
    import html
    out=Path(out);p=out/'results/report.html';p.parent.mkdir(exist_ok=True)
    esc=lambda x:html.escape(str(x)); rows=[]
    for r in results:
        checks=''.join('<tr>'+''.join('<td>'+esc(c.get(k,''))+'</td>' for k in ('time_ms','signal','value','actual','passed'))+'</tr>' for c in r.get('checks',[]))
        rows.append(f'<section><h2>{esc(r["test_id"])} — {esc(r["status"])}</h2><p>{esc(r.get("error",""))}</p><table><tr><th>Time (ms)</th><th>Signal</th><th>Expected</th><th>Actual</th><th>Pass</th></tr>{checks}</table></section>')
    p.write_text('<!doctype html><meta charset="utf-8"><title>Virtual RTE report</title><style>body{font:15px Segoe UI,sans-serif;margin:40px;color:#172638}table{border-collapse:collapse;width:100%}td,th{padding:9px;border-bottom:1px solid #ddd;text-align:left}section{margin:30px 0}h2{color:#126f79}</style><h1>Integration test report</h1><p>PC virtual runtime; not a certified Simulink baseline comparison.</p>'+''.join(rows),encoding='utf-8');return p
