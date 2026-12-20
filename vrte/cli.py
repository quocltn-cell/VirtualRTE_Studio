import argparse,json,sys
from pathlib import Path
from .analyzer import analyze,Error,dump
from .generator import generate,build,load,validate
from .engine import import_excel,run_test,report,debug_script

def main():
    p=argparse.ArgumentParser(prog='vrte');p.add_argument('--out',required=True);sp=p.add_subparsers(dest='action',required=True)
    a=sp.add_parser('analyze');a.add_argument('codegen');a.add_argument('--arxml');a.add_argument('--src');a.add_argument('--shared');a.add_argument('--top');a.add_argument('--force',action='store_true')
    sp.add_parser('generate');b=sp.add_parser('build');b.add_argument('--clean',action='store_true');b.add_argument('--config',default='Debug')
    e=sp.add_parser('import-excel');e.add_argument('files',nargs='+');e.add_argument('--common',nargs='*',default=[]);e.add_argument('--parameters');e.add_argument('--save',default='testcases.json')
    r=sp.add_parser('test');r.add_argument('json_file');r.add_argument('--no-trace',action='store_true');d=sp.add_parser('debug');d.add_argument('json_file');d.add_argument('test_id');d.add_argument('script')
    a=p.parse_args();out=Path(a.out)
    try:
        if a.action=='analyze':
            m=analyze(a.codegen,out,a.arxml,a.src,a.shared,a.top);print(json.dumps(m['stats'],indent=2));print('Unverified:',len(m['unverified']));
            for d in m.get('arxml_duplicates',[]):
                print(f"ARXML duplicate ignored: {d['path']} ({d['tag']})\n  Kept: {d['first_file']}\n  Duplicate: {d['duplicate_file']}")
            for d in m.get('port_interface_recovered',[]):print('Interface recovered:',d['subject'],d['interface'],d['source'])
            for d in m.get('port_interface_issues',[]):print('UNVERIFIED:',d['subject'],d['reason'],d['detail'])
            print('Port diagnostics:',out/'port_diagnostics.json')
            if m['unsupported_rte']:print(m['unsupported_rte'],file=sys.stderr);return 3
            validate(m)
        elif a.action=='generate':print('\n'.join(generate(out)))
        elif a.action=='build':print(build(out,a.clean,config=a.config))
        elif a.action=='import-excel':dump(out/a.save,import_excel(load(out),a.files,a.common,a.parameters))
        elif a.action=='debug':
            cases=json.loads(Path(a.json_file).read_text());debug_script(out,next(x for x in cases if x['test_id']==a.test_id),a.script)
        elif a.action=='test':
            results=[]
            for t in json.loads(Path(a.json_file).read_text()):
                try:r=run_test(out,t,not a.no_trace)
                except Exception as ex:r={'test_id':t['test_id'],'status':'ERROR','error':str(ex)}
                results.append(r);print(r['test_id'],r['status'],r.get('error',''))
            print(report(out,results));return 0 if results and all(r['status']=='PASS' for r in results) else 1
        return 0
    except Exception as e:print('ERROR:',e,file=sys.stderr);return 1
if __name__=='__main__':sys.exit(main())
