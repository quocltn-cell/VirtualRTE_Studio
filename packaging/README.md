# Developer packaging

End users should download the EXE from Releases, not build from source.

From the repository root on Windows x64 (Python 3.12, CMake, supported C compiler):

```powershell
py -3.12-64 -m venv .venv-build
.\.venv-build\Scripts\python.exe -m pip install -r packaging/requirements-build.txt
.\.venv-build\Scripts\python.exe -m vrte.gui
.\.venv-build\Scripts\python.exe -m pytest -q tests/test_pipeline.py
.\.venv-build\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --windowed --name VirtualRTE_Studio --paths . --add-data "vrte/Harness.c;vrte" --exclude-module PyQt5 --exclude-module PyQt6 --exclude-module PySide2 packaging/run_studio.py
```

The EXE is at `dist/VirtualRTE_Studio.exe`. Increment `vrte/__init__.py` before a new release. The main workflow runs regression and frozen smoke tests before publishing a new version; existing versioned releases are not overwritten. See `docs/VALIDATION.txt` for validation history.
