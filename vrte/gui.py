import sys,json,time,csv,math,traceback,webbrowser
from pathlib import Path
from PySide6.QtCore import Qt,QAbstractTableModel,QModelIndex,QThread,Signal,QTimer,QSortFilterProxyModel
from PySide6.QtWidgets import (QApplication,QMainWindow,QWidget,QVBoxLayout,QHBoxLayout,QFormLayout,QLabel,QLineEdit,QPushButton,QFileDialog,QTabWidget,QTableView,QListWidget,QListWidgetItem,QPlainTextEdit,QSplitter,QCheckBox,QMessageBox,QComboBox,QSpinBox,QHeaderView,QProgressBar)
from PySide6.QtGui import QColor,QFont
import pyqtgraph as pg
from . import __version__
from .analyzer import analyze,Error
from .generator import generate,build,load,validate
from .engine import import_excel,run_test,report,debug_script,executable,Session

STYLE='''QWidget{background:#f4f7fa;color:#23354a;font-family:Segoe UI;font-size:13px}QMainWindow{background:#f4f7fa} QLabel#brand{font-size:24px;font-weight:700;color:#15344c} QLabel#sub{color:#61758a} QPushButton{background:#fff;border:1px solid #cbd6e0;border-radius:6px;padding:8px 14px;font-weight:600} QPushButton:hover{background:#e7f3f4;border-color:#168a91} QPushButton#primary{background:#087f85;color:white;border:1px solid #087f85} QPushButton:disabled{color:#9aa6b2;background:#e8edf1} QLineEdit,QPlainTextEdit,QListWidget,QTableView,QComboBox,QSpinBox{background:white;border:1px solid #d4dee7;border-radius:5px;padding:5px;selection-background-color:#d1eceb;selection-color:#123a49} QHeaderView::section{background:#e8eef4;border:0;padding:8px;font-weight:600} QTabBar::tab{padding:12px 25px;background:#e8eef4;margin-right:3px;border-top-left-radius:5px;border-top-right-radius:5px} QTabBar::tab:selected{background:white;color:#087f85;border-bottom:3px solid #087f85;font-weight:700} QTabWidget::pane{border:1px solid #d4dee7;background:white} QSplitter::handle{background:#d9e3eb} QProgressBar{border:0;background:#e2eaf0;border-radius:4px;text-align:center}QProgressBar::chunk{background:#087f85;border-radius:4px}'''
class Worker(QThread):
    message=Signal(str); result=Signal(object); failure=Signal(str)
    def __init__(self,fn):super().__init__();self.fn=fn
    def run(self):
        try:self.result.emit(self.fn(self.message.emit))
        except Exception:self.failure.emit(traceback.format_exc())
class Cells(QAbstractTableModel):
    columns=['Owner','Port','Element','Type','Direction','Verification']
    def __init__(self,rows):super().__init__();self.rows=rows
    def rowCount(self,parent=QModelIndex()):return 0 if parent.isValid() else len(self.rows)
    def columnCount(self,parent=QModelIndex()):return len(self.columns)
    def headerData(self,i,o,role=Qt.DisplayRole):return self.columns[i] if o==Qt.Horizontal and role==Qt.DisplayRole else None
    def data(self,index,role=Qt.DisplayRole):
        if not index.isValid():return None
        c=self.rows[index.row()]; vals=[c['owner'],c['port'],c['element'],c['type'],'External in' if c['external_input'] else 'External out' if c['external_output'] else 'Internal','UNVERIFIED' if c['unverified'] else 'Verified']
        if role==Qt.DisplayRole:return vals[index.column()]
        if role==Qt.ForegroundRole and index.column()==5:return QColor('#b42318' if c['unverified'] else '#087f85')
class Window(QMainWindow):
    def __init__(self):
        super().__init__();self.setWindowTitle(f'Virtual RTE Studio v{__version__} | VCU Integration Testing');self.resize(1380,850);self.cases=[];self.results=[];self.worker=None;self.live=None;self.live_watch=[];self.live_data={};self.fields={};self.actions=[]
        central=QWidget();self.setCentralWidget(central);v=QVBoxLayout(central);v.setContentsMargins(18,14,18,12);v.setSpacing(10)
        head=QHBoxLayout();brand=QLabel('Virtual RTE Studio');brand.setObjectName('brand');head.addWidget(brand);head.addStretch();self.state=QLabel('●  Ready');head.addWidget(self.state);self.elapsed=QLabel('00:00:00');head.addWidget(self.elapsed);v.addLayout(head);sub=QLabel('AUTOSAR software integration  /  native C runtime  /  MATLAB-free execution');sub.setObjectName('sub');v.addWidget(sub)
        self.summary=QLabel('SWCs —     •     Runnables —     •     Cells —     •     Unverified —');v.addWidget(self.summary);self.tabs=QTabWidget();v.addWidget(self.tabs,1)
        self.setting();self.run_tab();self.data_tab();self.signals_tab();self.progress=QProgressBar();self.progress.setRange(0,1);self.progress.setValue(0);v.addWidget(self.progress);self.statusBar().showMessage('Choose a codegen folder and separate output folder.');self.timer=QTimer();self.timer.timeout.connect(self.clock);self.live_timer=QTimer();self.live_timer.timeout.connect(lambda:self.live_step(1));self.started=0
    def clock(self):self.elapsed.setText(time.strftime('%H:%M:%S',time.gmtime(time.monotonic()-self.started)))
    def button(self,label,fn,primary=False):
        b=QPushButton(label);b.clicked.connect(fn);self.actions.append(b)
        if primary:b.setObjectName('primary')
        return b
    def panel(self,title):
        w=QWidget();l=QVBoxLayout(w);lab=QLabel(title);lab.setStyleSheet('font-size:15px;font-weight:700;color:#173c51');l.addWidget(lab);return w,l
    def field(self,form,label,key,folder=True):
        w=QWidget();l=QHBoxLayout(w);l.setContentsMargins(0,0,0,0);e=QLineEdit();self.fields[key]=e;l.addWidget(e);b=QPushButton('Browse');l.addWidget(b);b.clicked.connect(lambda: e.setText((QFileDialog.getExistingDirectory(self,label) if folder else QFileDialog.getOpenFileName(self,label)[0]) or e.text()));form.addRow(label,w)
    def setting(self):
        w=QWidget();l=QVBoxLayout(w);form=QFormLayout();l.addLayout(form)
        for label,key in [('Codegen folder','root'),('Output folder','out'),('ARXML override (optional)','arxml'),('Source override (optional)','src'),('Shared utilities (optional)','shared')]:self.field(form,label,key)
        self.field(form,'Parameter file (.m)','param',False)
        top=QLineEdit();self.fields['top']=top;form.addRow('Top composition (optional)',top)
        buttons=QHBoxLayout();l.addLayout(buttons)
        for label,fn in [('Analyze',lambda:self.pipeline('analyze')),('Generate',lambda:self.pipeline('generate')),('Build',lambda:self.pipeline('build')),('Rebuild all',lambda:self.pipeline('all'))]:buttons.addWidget(self.button(label,fn,label=='Rebuild all'))
        buttons.addStretch();split=QSplitter(Qt.Horizontal);l.addWidget(split,1)
        left,vl=self.panel('Testcase sources');split.addWidget(left)
        self.excel=QListWidget();self.common=QListWidget()
        for label,listw in [('Test Case Excel Files',self.excel),('Test Common Files',self.common)]:
            vl.addWidget(QLabel(label));vl.addWidget(listw,1);h=QHBoxLayout();h.addWidget(self.button('+ Add',lambda x=listw:self.add_files(x)));h.addWidget(self.button('− Remove',lambda x=listw:self.remove_files(x)));vl.addLayout(h)
        vl.addWidget(self.button('Reload Testcase',self.reload,True));vl.addWidget(self.button('Load JSON cases',self.load_json));mid,ml=self.panel('Import selection');self.import_list=QListWidget();ml.addWidget(self.import_list,1);ml.addWidget(self.button('Import checked cases',self.import_checked,True));split.addWidget(mid);right,rl=self.panel('Build log');self.buildlog=QPlainTextEdit();self.buildlog.setReadOnly(True);rl.addWidget(self.buildlog,1);split.addWidget(right);split.setSizes([350,350,500]);self.tabs.addTab(w,'01  Setting')
    def add_files(self,w):
        paths=QFileDialog.getOpenFileNames(self,'Choose Excel files','','Excel (*.xlsx *.xlsm)')[0];existing={w.item(i).text() for i in range(w.count())}
        for p in paths:
            if p not in existing:w.addItem(p)
    def remove_files(self,w):
        for item in w.selectedItems():w.takeItem(w.row(item))
    def out(self):
        p=self.fields['out'].text().strip()
        if not p:raise Error('Select output folder')
        return Path(p)
    def background(self,fn,done,log):
        if self.worker and self.worker.isRunning():return
        self.live_timer.stop();self.started=time.monotonic();self.timer.start(250);self.state.setText('●  Working');self.progress.setRange(0,0)
        for a in self.actions:a.setEnabled(False)
        self.worker=Worker(fn);self.worker.message.connect(log.appendPlainText);self.worker.result.connect(done);self.worker.failure.connect(lambda e:self.fail(e,log));self.worker.finished.connect(self.finished);self.worker.start()
    def finished(self):
        self.timer.stop();self.clock();self.progress.setRange(0,1);self.progress.setValue(1)
        for a in self.actions:a.setEnabled(True)
    def fail(self,e,log=None):
        if log is not None:log.appendPlainText(e)
        self.state.setText('●  ERROR');self.statusBar().showMessage(e.splitlines()[-1]);QMessageBox.critical(self,'Operation failed',e[-5000:])
    def pipeline(self,stage):
        try:out=self.out();f={k:v.text().strip() or None for k,v in self.fields.items()}
        except Exception as e:self.fail(str(e));return
        self.close_live();self.buildlog.clear()
        def task(log):
            if stage in ('analyze','all'):
                log('Analyzing ARXML and C sources…');m=analyze(f['root'] or '',out,f['arxml'],f['src'],f['shared'],f['top']);log(json.dumps(m['stats'],indent=2));
                for d in m.get('arxml_duplicates',[]):
                    log(f"ARXML duplicate ignored: {d['path']} ({d['tag']})\n  Kept: {d['first_file']}\n  Duplicate: {d['duplicate_file']}")
                for d in m.get('arxml_vfb_fragments',[]):
                    log(f"VFB timing fragment retained: {d['path']}\n  First: {d['first_file']}\n  Fragment: {d['fragment_file']}")
                for d in m.get('port_interface_recovered',[]):
                    log(f"Interface recovered: {d['subject']} -> {d['interface']} | ARXML: {d['source']}")
                for u in m['unverified']:log('UNVERIFIED '+u['subject']+' — '+u['reason']+' | '+u.get('detail',''))
                log('Port diagnostics: '+str(out/'port_diagnostics.json'))
                for err in m['errors']:log('ERROR '+err)
                for api in m['unsupported_rte']:log('UNSUPPORTED RTE '+str(api))
                if stage=='all':validate(m)
            if stage in ('generate','all'):
                log('Generating Virtual RTE and scheduler…');
                for line in generate(out):log('WARNING '+line)
            if stage in ('build','all'):log('Executable: '+str(build(out,True,log)))
            return load(out)
        def done(m):
            self.set_manifest(m)
            if stage=='analyze' and (m['errors'] or m['unsupported_rte']):
                self.state.setText('●  Analyze completed with errors')
                self.statusBar().showMessage('Build blocked: check the build log and port_diagnostics.json.')
            else:
                self.state.setText('●  '+stage.title()+' completed')
                self.statusBar().showMessage('Stage complete. Check schedule warnings before comparing to vehicle.')
        self.background(task,done,self.buildlog)
    def set_manifest(self,m):
        self.summary.setText(f"SWCs {len(m['swcs'])}     •     Runnables {len(m['runnables'])}     •     Cells {len(m['cells'])}     •     Unverified {len(m['unverified'])}");self.model=Cells(m['cells']);self.proxy.setSourceModel(self.model)
    def reload(self):
        try:out=self.out();files=[self.excel.item(i).text() for i in range(self.excel.count())];common=[self.common.item(i).text() for i in range(self.common.count())];param=self.fields['param'].text() or None
        except Exception as e:self.fail(str(e));return
        self.background(lambda log:import_excel(load(out),files,common,param),self.populate_import,self.buildlog)
    def load_json(self):
        p=QFileDialog.getOpenFileName(self,'Load JSON cases','','JSON (*.json)')[0]
        if p:
            try:self.populate_import(json.loads(Path(p).read_text()))
            except Exception as e:self.fail(str(e),self.buildlog)
    def populate_import(self,cases):
        self.pending=cases;self.import_list.clear()
        for t in cases:
            i=QListWidgetItem(t['test_id']);i.setCheckState(Qt.Checked);self.import_list.addItem(i)
        self.state.setText(f'●  {len(cases)} cases loaded')
    def import_checked(self):
        self.cases=[t for i,t in enumerate(getattr(self,'pending',[])) if self.import_list.item(i).checkState()==Qt.Checked];self.run_list.clear();self.results=[];self.case_combo.clear()
        for t in self.cases:
            it=QListWidgetItem(t['test_id']);it.setCheckState(Qt.Checked);self.run_list.addItem(it)
        self.statusBar().showMessage(f'{len(self.cases)} imported');self.tabs.setCurrentIndex(1)
    def run_tab(self):
        w=QWidget();l=QVBoxLayout(w);h=QHBoxLayout();l.addLayout(h);h.addWidget(self.button('Run Test',lambda:self.run_cases(False),True));h.addWidget(self.button('Run Selected',lambda:self.run_cases(True)));h.addWidget(self.button('Debug Selected',self.debug));h.addWidget(self.button('Gen Report',self.gen_report));self.record=QCheckBox('Record trace');self.record.setChecked(True);h.addWidget(self.record);h.addStretch();sp=QSplitter(Qt.Horizontal);l.addWidget(sp,1);p,pl=self.panel('Test Explorer');self.run_list=QListWidget();pl.addWidget(self.run_list);pl.addWidget(self.button('Select all',lambda:[self.run_list.item(i).setCheckState(Qt.Checked) for i in range(self.run_list.count())]));sp.addWidget(p);p,pl=self.panel('Run log');self.runlog=QPlainTextEdit();self.runlog.setReadOnly(True);pl.addWidget(self.runlog);sp.addWidget(p);sp.setSizes([430,850]);self.tabs.addTab(w,'02  Run Test')
    def run_cases(self,selected):
        try:out=self.out();idx=[self.run_list.row(i) for i in self.run_list.selectedItems()] if selected else [i for i in range(self.run_list.count()) if self.run_list.item(i).checkState()==Qt.Checked];cases=[self.cases[i] for i in idx];record=self.record.isChecked();
        except Exception as e:self.fail(str(e));return
        if not cases:self.fail('Select at least one testcase');return
        self.runlog.clear()
        def task(log):
            results=[]
            for t in cases:
                log('Testcase Running: '+t['test_id'])
                try:r=run_test(out,t,record)
                except Exception as e:r={'test_id':t['test_id'],'status':'ERROR','error':str(e)}
                log(t['test_id']+': '+r['status']+' '+r.get('error',''));results.append(r)
            return results
        def done(rs):
            self.results=rs;self.case_combo.clear()
            for r in rs:
                self.case_combo.addItem(r['test_id']+' — '+r['status'])
                for i in range(self.run_list.count()):
                    if self.cases[i]['test_id']==r['test_id']:
                        it=self.run_list.item(i);it.setBackground(QColor('#d9f3e8' if r['status']=='PASS' else '#fce1e1'))
            passed=sum(r['status']=='PASS' for r in rs);self.runlog.appendPlainText(f'Test Result: {passed} PASS / {len(rs)-passed} FAIL or ERROR');self.state.setText(f'●  {passed}/{len(rs)} PASS')
        self.background(task,done,self.runlog)
    def debug(self):
        try:
            i=self.run_list.currentRow();
            if i<0:raise Error('Select a testcase')
            out=self.out();p=out/'debug_case.txt';debug_script(out,self.cases[i],p);exe,*_=executable(out);self.runlog.appendPlainText(f'Debug executable: {exe}\nArguments: {p}\nOpen in Visual Studio / GDB, set a breakpoint in application runnable.');self.statusBar().showMessage('Debug script exported')
        except Exception as e:self.fail(str(e),self.runlog)
    def gen_report(self):
        try:
            if not self.results:raise Error('Run tests first')
            p=report(self.out(),self.results);webbrowser.open(p.resolve().as_uri());self.runlog.appendPlainText(str(p))
        except Exception as e:self.fail(str(e),self.runlog)
    def data_tab(self):
        w=QWidget();l=QVBoxLayout(w);h=QHBoxLayout();l.addLayout(h);self.case_combo=QComboBox();self.case_combo.currentIndexChanged.connect(self.load_trace);h.addWidget(self.case_combo,1);self.cursor_input=QLineEdit('0');self.cursor_input.setMaximumWidth(110);self.cursor_input.returnPressed.connect(self.move_cursor);h.addWidget(QLabel('Time (ms)'));h.addWidget(self.cursor_input);sp=QSplitter(Qt.Horizontal);l.addWidget(sp,1);p,pl=self.panel('Recorded signals');self.filter=QLineEdit();self.filter.setPlaceholderText('Filter signals…');pl.addWidget(self.filter);self.filter.textChanged.connect(lambda s:[self.trace_list.item(i).setHidden(s.lower() not in self.trace_list.item(i).text().lower()) for i in range(self.trace_list.count())]);self.trace_list=QListWidget();self.trace_list.itemChanged.connect(self.draw_trace);pl.addWidget(self.trace_list,1);self.readout=QPlainTextEdit();self.readout.setReadOnly(True);pl.addWidget(self.readout);sp.addWidget(p);self.plot=pg.PlotWidget(background='w');self.plot.showGrid(x=True,y=True,alpha=.25);self.plot.setLabel('bottom','Time','ms');sp.addWidget(self.plot);sp.setSizes([360,900]);self.tabs.addTab(w,'03  Data');self.trace={};self.cursor=None
    def load_trace(self,i):
        self.trace_list.blockSignals(True);self.trace_list.clear();self.trace={}
        if i>=0 and i<len(self.results):
            r=self.results[i];p=r.get('trace')
            if p and Path(p).exists():
                with open(p,newline='') as f:
                    reader=csv.DictReader(f);self.trace={k:[] for k in reader.fieldnames or []}
                    for row in reader:
                        for k in self.trace:
                            try:self.trace[k].append(float(row[k]))
                            except (ValueError,TypeError):self.trace[k].append(float('nan'))
                asserted={c['signal'] for c in r.get('checks',[])}
                for k in self.trace:
                    if k=='time_ms':continue
                    it=QListWidgetItem(k);it.setCheckState(Qt.Checked if k in asserted else Qt.Unchecked);self.trace_list.addItem(it)
        self.trace_list.blockSignals(False);self.draw_trace()
    def draw_trace(self,*_):
        self.plot.clear();self.plot.addLegend();ts=self.trace.get('time_ms',[])
        for i in range(self.trace_list.count()):
            it=self.trace_list.item(i)
            if it.checkState()==Qt.Checked:self.plot.plot(ts,self.trace[it.text()],pen=pg.mkPen(pg.intColor(i),width=2),name=it.text(),connect='finite')
        self.cursor=pg.InfiniteLine(pos=float(self.cursor_input.text() or 0),angle=90,movable=True,pen=pg.mkPen('#183952',width=2));self.plot.addItem(self.cursor);self.cursor.sigPositionChanged.connect(self.cursor_changed);self.cursor_changed()
    def move_cursor(self):
        try:self.cursor.setValue(float(self.cursor_input.text()))
        except Exception:self.statusBar().showMessage('Invalid cursor time')
    def cursor_changed(self,*_):
        if self.cursor is None:return
        t=self.cursor.value();self.cursor_input.setText(f'{t:.3f}');ts=self.trace.get('time_ms',[])
        if not ts:return
        import bisect
        i=max(0,min(len(ts)-1,bisect.bisect_right(ts,t)-1));self.readout.setPlainText('\n'.join(f'{it.text()} = {self.trace[it.text()][i]:g}' for it in [self.trace_list.item(j) for j in range(self.trace_list.count())] if it.checkState()==Qt.Checked))
    def signals_tab(self):
        w=QWidget();l=QVBoxLayout(w);h=QHBoxLayout();l.addLayout(h);self.search=QLineEdit();self.search.setPlaceholderText('Search owner, port, signal…');h.addWidget(self.search,1);h.addWidget(self.button('Load manifest',self.load_manifest));h.addWidget(self.button('Watch',self.watch));h.addWidget(self.button('Step',lambda:self.live_step(1)));h.addWidget(self.button('Run',self.live_run,True));h.addWidget(self.button('Stop',lambda:self.live_timer.stop()));h.addWidget(self.button('Reset',self.close_live));self.speed=QSpinBox();self.speed.setRange(10,2000);self.speed.setValue(100);self.speed.setSuffix(' ms UI');h.addWidget(self.speed);sp=QSplitter(Qt.Vertical);l.addWidget(sp,1);self.table=QTableView();self.model=Cells([]);self.proxy=QSortFilterProxyModel();self.proxy.setSourceModel(self.model);self.proxy.setFilterKeyColumn(-1);self.proxy.setFilterCaseSensitivity(Qt.CaseInsensitive);self.search.textChanged.connect(self.proxy.setFilterFixedString);self.table.setModel(self.proxy);self.table.setSelectionBehavior(QTableView.SelectRows);self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch);sp.addWidget(self.table);self.liveplot=pg.PlotWidget(background='w');self.liveplot.addLegend();self.liveplot.showGrid(x=True,y=True,alpha=.2);self.liveplot.setLabel('bottom','Time','ms');sp.addWidget(self.liveplot);sp.setSizes([330,420]);h=QHBoxLayout();l.addLayout(h);self.value=QLineEdit();self.value.setPlaceholderText('Value for selected cell');h.addWidget(self.value);h.addWidget(self.button('Set',lambda:self.write_live('set')));h.addWidget(self.button('Force',lambda:self.write_live('force')));h.addWidget(self.button('Release',lambda:self.write_live('release')));self.tabs.addTab(w,'04  Signals')
    def load_manifest(self):
        try:self.set_manifest(load(self.out()))
        except Exception as e:self.fail(str(e))
    def selected_cell(self):
        i=self.table.currentIndex();
        if not i.isValid():raise Error('Select a signal row')
        c=self.model.rows[self.proxy.mapToSource(i).row()];return ' '.join(c[k] for k in ('owner','port','element'))
    def session(self):
        if self.live is None:self.live=Session(executable(self.out())[0]);self.live_watch=[];self.live_data={'t':[]};self.live_started=False
        return self.live
    def watch(self):
        try:
            c=self.selected_cell();s=self.session();s.command('watch '+c)
            if c not in self.live_watch:self.live_watch.append(c);self.live_data[c]=[float('nan')]*len(self.live_data['t'])
            self.statusBar().showMessage('Watching '+c)
        except Exception as e:self.fail(str(e))
    def write_live(self,kind):
        try:self.session().command(kind+' '+self.selected_cell()+(' '+self.value.text() if kind!='release' else ''));self.statusBar().showMessage(kind+' OK')
        except Exception as e:self.fail(str(e))
    def live_run(self):self.live_timer.start(self.speed.value())
    def live_step(self,n):
        try:
            s=self.session()
            for _ in range(n):
                if not self.live_started:
                    s.command('start');row=['0']+[s.command('get '+k) for k in self.live_watch];self.live_started=True
                else:row=s.command('tick').split()
                self.live_data['t'].append(float(row[0]));
                for k,v in zip(self.live_watch,row[1:]):self.live_data[k].append(float(v) if v!='NA' else float('nan'))
            self.liveplot.clear();self.liveplot.addLegend()
            for i,k in enumerate(self.live_watch):self.liveplot.plot(self.live_data['t'][-5000:],self.live_data[k][-5000:],pen=pg.mkPen(pg.intColor(i),width=2),name=k,connect='finite')
        except Exception as e:self.live_timer.stop();self.fail(str(e))
    def close_live(self):
        self.live_timer.stop()
        if self.live:self.live.close();self.live=None
    def closeEvent(self,e):
        if self.worker and self.worker.isRunning():e.ignore();return
        self.close_live();e.accept()
def main():
    app=QApplication(sys.argv);app.setStyle('Fusion');app.setStyleSheet(STYLE);w=Window();w.show();return app.exec()
if __name__=='__main__':sys.exit(main())
