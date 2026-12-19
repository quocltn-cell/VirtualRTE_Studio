"""Absolute-import entry point for the Windows desktop executable."""
import os
import sys
import traceback
from pathlib import Path

def smoke(demo_dir):
    import json
    import tempfile
    import shutil
    from PySide6.QtWidgets import QApplication
    from vrte.gui import Window
    from vrte.analyzer import analyze
    from vrte.generator import generate, build
    from vrte.engine import import_excel, run_test
    app = QApplication([])
    w = Window()
    w.show()
    app.processEvents()
    assert w.tabs.count() == 4
    w.close()
    demo = Path(demo_dir).resolve()
    with tempfile.TemporaryDirectory(prefix='vrte-exe-') as tmp:
        root = Path(tmp) / 'codegen'
        out = Path(tmp) / 'output'
        shutil.copytree(demo / 'codegen', root)
        m = analyze(root, out)
        assert m['stats']['cells'] == 4
        generate(out)
        assert (out / 'generated' / 'Harness.c').is_file()
        build(out, log=lambda _: None)
        case = json.loads((demo / 'testcases.json').read_text())[0]
        assert run_test(out, case)['status'] == 'PASS'
        cases = import_excel(m, [demo / 'testcases.xlsx'], [demo / 'common.xlsx'], demo / 'parameters.m')
        assert run_test(out, cases[0])['status'] == 'PASS'

def main():
    # Windowed PyInstaller builds do not provide standard console streams.
    for name in ('stdin', 'stdout', 'stderr'):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, 'r' if name == 'stdin' else 'w'))
    if len(sys.argv) == 4 and sys.argv[1] == '--self-test':
        report = Path(sys.argv[3]).resolve()
        try:
            smoke(sys.argv[2])
            report.write_text('PASS: GUI, bundled Harness.c, native demo, JSON and Excel\n', encoding='utf-8')
            return 0
        except Exception:
            report.write_text(traceback.format_exc(), encoding='utf-8')
            return 1
    from vrte.gui import main as gui_main
    return gui_main()

if __name__ == '__main__':
    sys.exit(main())
