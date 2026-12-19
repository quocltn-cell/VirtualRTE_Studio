from pathlib import Path
from xml.etree.ElementTree import Element,SubElement,tostring
import json
from openpyxl import Workbook
root=Path(__file__).resolve().parents[1]/'demo'; ar=root/'codegen/arxml'; ar.mkdir(parents=True,exist_ok=True)
def add(p,tag,text=None):
    e=SubElement(p,tag);e.text=text;return e
def obj(p,tag,n):
    e=add(p,tag);add(e,'SHORT-NAME',n);return e
x=Element('AUTOSAR',xmlns='http://autosar.org/schema/r4.0');p=obj(add(x,'AR-PACKAGES'),'AR-PACKAGE','Demo');el=add(p,'ELEMENTS');b=obj(el,'SW-BASE-TYPE','uint16');add(b,'BASE-TYPE-SIZE','16');i=obj(el,'SENDER-RECEIVER-INTERFACE','Data');v=obj(add(i,'DATA-ELEMENTS'),'VARIABLE-DATA-PROTOTYPE','Value');add(v,'TYPE-TREF','/Demo/uint16')
def ports(e,ps):
    pp=add(e,'PORTS')
    for pn,d in ps:
        a=obj(pp,d+'-PORT-PROTOTYPE',pn);add(a,'PROVIDED-INTERFACE-TREF' if d=='P' else 'REQUIRED-INTERFACE-TREF','/Demo/Data')
def swc(n,ps,body,period='0.01'):
    e=obj(el,'APPLICATION-SW-COMPONENT-TYPE',n);ports(e,ps);ib=obj(add(e,'INTERNAL-BEHAVIORS'),'SWC-INTERNAL-BEHAVIOR','IB');r=obj(add(ib,'RUNNABLES'),'RUNNABLE-ENTITY','Run');add(r,'SYMBOL',n+'_Run');evt=obj(add(ib,'EVENTS'),'TIMING-EVENT','Cycle');add(evt,'START-ON-EVENT-REF',f'/Demo/{n}/IB/Run');add(evt,'PERIOD',period)
    f=root/f'codegen/src/{n}_autosar_rtw';f.mkdir(parents=True,exist_ok=True);(f/(n+'.c')).write_text(f'#include "Rte_{n}.h"\nvoid {n}_Run(void){{ {body} }}\n')
swc('Producer',[('External_In','R'),('Feedback_inp','R'),('Feedback','P')],'uint16 a,b; (void)Rte_Read_External_In_Value(&a); (void)Rte_Read_Feedback_inp_Value(&b); (void)Rte_Write_Feedback_Value(a+b);')
swc('Consumer',[('Feed','R'),('Result','P')],'uint16 a; (void)Rte_Read_Feed_Value(&a); (void)Rte_Write_Result_Value(a*2);')
swc('Observer',[('Feed','R'),('Result','P')],'uint16 a; a=Rte_IRead_Run_Feed_Value(); (void)Rte_Write_Result_Value(a+1);','0.02')
def comp(n,ps,children):
    e=obj(el,'COMPOSITION-SW-COMPONENT-TYPE',n);ports(e,ps);cc=add(e,'COMPONENTS')
    for inst,ty in children:
        a=obj(cc,'SW-COMPONENT-PROTOTYPE',inst);add(a,'TYPE-TREF','/Demo/'+ty)
    return add(e,'CONNECTORS')
def inner(c,tag,comp,inst,ty,port,d):
    a=add(c,tag);add(a,'CONTEXT-COMPONENT-REF',f'/Demo/{comp}/{inst}');add(a,'TARGET-'+d+'-PORT-REF',f'/Demo/{ty}/{port}')
def asm(cs,comp,n,a,b):
    c=obj(cs,'ASSEMBLY-SW-CONNECTOR',n);inner(c,'PROVIDER-IREF',comp,*a,'P');inner(c,'REQUESTER-IREF',comp,*b,'R')
def deleg(cs,comp,n,a,outer,d):
    c=obj(cs,'DELEGATION-SW-CONNECTOR',n);inner(c,'INNER-PORT-IREF',comp,*a,d);add(c,'OUTER-PORT-REF',f'/Demo/{comp}/{outer}')
cs=comp('Inner',[('Input','R'),('Output','P')],[('Prod','Producer')]);deleg(cs,'Inner','In',('Prod','Producer','External_In'),'Input','R');deleg(cs,'Inner','Out',('Prod','Producer','Feedback'),'Output','P');asm(cs,'Inner','Self',('Prod','Producer','Feedback'),('Prod','Producer','Feedback_inp'))
cs=comp('Top',[('Input','R'),('Output','P'),('Observe','P')],[('Sub','Inner'),('Cons','Consumer'),('Obs','Observer')]);deleg(cs,'Top','In',('Sub','Inner','Input'),'Input','R');asm(cs,'Top','ToCons',('Sub','Inner','Output'),('Cons','Consumer','Feed'));asm(cs,'Top','ToObs',('Sub','Inner','Output'),('Obs','Observer','Feed'));deleg(cs,'Top','Out',('Cons','Consumer','Result'),'Output','P');deleg(cs,'Top','ObsOut',('Obs','Observer','Result'),'Observe','P')
(ar/'demo.arxml').write_bytes(tostring(x,encoding='utf-8',xml_declaration=True))
cases=[{'test_id':'Fanout_and_self_loop','initial_conditions':{'EXT_Input.Input.Value':3},'sequence':[{'time_ms':10,'signal':'EXT_Input.Input.Value','value':2}],'expectations':[{'time_ms':0,'signal':'Cons.Result.Value','value':6},{'time_ms':10,'signal':'Cons.Result.Value','value':10},{'time_ms':20,'signal':'Obs.Result.Value','value':8}],'watch':['Sub/Prod.Feedback.Value'],'simulation_duration_ms':20}]
(root/'testcases.json').write_text(json.dumps(cases,indent=2))
head=['Testcase_name','Time(ms)','Type','Bus','Signal','Value','Description'];w=Workbook();s=w.active;s.append(head);s.append(['Precondition',0,'I','Input','Value','P_START']);s.append(['End']);w.save(root/'common.xlsx');w=Workbook();s=w.active;s.append(head);s.append(['Excel_Fanout',None,'Func','Precondition']);s.append([None,0,'O','Result','Cons.Result.Value',6]);s.append([None,10,'I','Input','Value',2]);s.append([None,0,'O','Result','Cons.Result.Value',10]);s.append(['End']);w.save(root/'testcases.xlsx');(root/'parameters.m').write_text('P_START.Value = 3;\n')
