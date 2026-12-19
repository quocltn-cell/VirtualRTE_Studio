# Virtual RTE Studio — v0.1.2

Desktop prototype of the VCU AUTOSAR virtual RTE and software integration test framework. The application C sources are read-only inputs; all generated artifacts go to a separate output directory. No MATLAB executable is used.

## Windows executable (64-bit)

Download the `VirtualRTE_Studio-Windows-x64` artifact from a successful [Windows EXE build](https://github.com/quocltn-cell/VirtualRTE_Studio/actions/workflows/windows-exe.yml), extract it, and double-click `VirtualRTE_Studio.exe`. Python, PySide6, NumPy and openpyxl are bundled. No Python installation or internet is required to open the packaged application. The first start can be slower while the one-file executable extracts its libraries. CMake and a supported C compiler (Visual Studio 2022 C++ Desktop workload recommended) are still needed to generate/build the native VCU runtime. Demo files are included next to the EXE in the CI artifact. The EXE is not code-signed.

To build the EXE yourself on Windows x64, install 64-bit Python 3.12 with the Python launcher and run `Build_EXE.bat` from the repository. It uses an isolated `.venv-build`, installs the packaging requirements, and writes `dist/VirtualRTE_Studio.exe`. Source-mode `Launch.bat` remains available. The CI workflow runs a source regression suite and a frozen smoke test (Qt window, bundled Harness.c, native demo compile and JSON/Excel testcase) before uploading the executable. See the individual Actions run for actual results.

## Start on Windows (source mode)

1. Install Python 3.11 or 3.12 (enable the Python launcher), CMake and Visual Studio 2022 / Build Tools with the **Desktop development with C++** workload, including Windows SDK. CMake can also use GCC/Clang with a configured environment.
2. Extract this ZIP to a writable folder, e.g. `C:\Tools\VirtualRTE_Studio`.
3. Double-click `Launch.bat`. On first start it creates a virtual environment and downloads dependencies. Internet access is needed for this first installation only.
4. In **Setting**, select a codegen root and an independent output folder. For the included demo use `demo\codegen` and `demo_output` (a sibling, NOT inside codegen). Optional path overrides are provided for ARXML, C sources, shared utilities and top composition.
5. Press **Rebuild all** (Analyze → Generate → Build clean). Read the build log and verify the manifest/schedule. A missing or unresolved required dependency blocks the pipeline.
6. Add `demo\testcases.xlsx`, `demo\common.xlsx` to their separate lists, and `demo\parameters.m` as parameter file. Click **Reload Testcase**, tick cases, **Import checked cases**. Or use **Load JSON cases** and select `demo\testcases.json`.
7. In **Run Test**, select cases and click **Run Test**. Open **Data** for a trace or **Gen Report** for HTML results. For debugging use **Debug Selected** to export a replay script, open the executable in Visual Studio and set the script path as the command argument. For direct stimulation use **Signals** to select, Set/Force/Release, Watch, Step and Run.

UI style: light navy/teal, resizable panes, color-coded test outcomes, virtualized searchable cell table, trace plot and shared cursor. Long build/import/test operations use a worker thread. Live stepping uses synchronous IPC per sample (can block on a slow or hung executable); no automatic debugger attachment or cancellation is included.

## CLI (no GUI required)

From the extracted folder:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install openpyxl
.\.venv\Scripts\python.exe -m vrte.cli --out demo_output analyze demo/codegen
.\.venv\Scripts\python.exe -m vrte.cli --out demo_output generate
.\.venv\Scripts\python.exe -m vrte.cli --out demo_output build --clean
.\.venv\Scripts\python.exe -m vrte.cli --out demo_output test demo/testcases.json
.\.venv\Scripts\python.exe -m vrte.cli --out demo_output import-excel demo/testcases.xlsx --common demo/common.xlsx --parameters demo/parameters.m
.\.venv\Scripts\python.exe -m vrte.cli --out demo_output test demo_output/testcases.json
```

Linux: replace the Python executable with `python3`, install `openpyxl`, CMake and a C compiler. Run commands from the project root. Use `python -m pytest -q tests/test_pipeline.py` after installing pytest for regression checks.

## Output

- `manifest.json`: source provenance, SWCs, runnables, RTE calls, cells, errors and unsupported APIs.
- `config/schedule.json`: edit `init_order` / `periodic_order` with `instance:runnable` entries. `strict: true` requires complete lists. Regenerate and rebuild after editing.
- `schedule_resolved.json`: actual order, tick and warnings. Derived data-flow order is NOT proof of vehicle scheduling.
- `generated/`: virtual AUTOSAR headers, `Rte.c`, `Sched.c`, `Harness.c`, CMakeLists.txt. Foundation headers and the shared Rte_Type.h use one include directory rather than separate per-layer directories.
- `build/bin/`: native C executable (Windows: `VCU_Test.exe`; Linux: `VCU_Test`).
- `results/`: trace CSV, result JSON, debug script, report HTML. A repeated run overwrites the matching testcase's artifacts.

## Verification and scope

Tested in Linux with GCC 14.2, CMake, Python and openpyxl on the included synthetic project: nested compositions, fan-out, self-loop, prefix collisions between SWCs, Rte_Read/Write/IRead, t=0, 10/20 ms multi-rate, Excel delta timing and initial macro, parameter mapping, JSON, FAIL detection, force/release, range checks, unsupported RTE and missing connection rejection, stale fingerprint and missing macro. `4 passed` regression tests. This is not a verification against real VCU codegen.

### Important limitations / design decisions

- **Multi-instantiation:** repeated instances of one atomic C implementation are rejected. Their C globals must be isolated; this is NOT solved by only creating separate RTE cells. Real specification mentions 37 types / 42 instances, so this is a material gap before real-project acceptance. Need actual generated source and instance mapping to implement safe instance isolation without changing application source.
- **IRead:** implemented runnable-entry snapshots as required by §§6.4/7.4. The separate assertion that the value is always from the previous cycle is not equivalent; exact behavior depends on execution order. Configure and validate against the baseline. Derived order uses cross-SWC data flow; cycles produce explicit warnings and omit conflicting derived edges; intra-SWC EOC parsing covers direct reference forms, not all AUTOSAR timing schemas.
- **ARXML duplicates (v0.1.1):** split AR-PACKAGE fragments share one logical index. Identical named definitions (including timing, datatypes and SWCs) are retained once, ignoring XML formatting and generated UUID attributes only. Child order, other attributes and values must match. Conflicting definitions or object types stop analysis with both source paths; arbitrary non-identical timing fragments are not merged. Deduplicated definitions and both source files appear in the manifest and build log. Source ARXML files remain unchanged.
- **Failure policy:** unresolved calls, unsupported APIs, malformed or mismatched connectors, and any *used* unverified cell block generation. This is deliberately stricter than allowing some builds with unresolved active ports. Unused unverified ports are reported and cannot be addressed by tests. No name-based connectivity is created. Source changes invalidate generation/build/test. Analysis is conservative and may reject unsupported ARXML variants or datatypes; scalar RTE only (array and structure declarations can be generated, aggregate RTE calls and aggregate text cell I/O are not implemented). C scanner is lexical, not a full compiler frontend; inspect real codegen for macro-expanded calls and alternate function signatures. Source-only C folders follow `<SWC>_autosar_rtw` convention.
- **Timing:** integer-microsecond scheduler. Excel/JSON events must align exactly to the GCD tick; no silent rounding. At each sample injections are applied before execution, then expectations are sampled. Testcase processes are independent; harness `reset` clears RTE state and invokes init but cannot generically reset arbitrary application globals inside a long-lived process. Live Reset restarts process. For text values only numeric and boolean signals are supported by the scalar runtime.
- **Toolchain/UI:** no Windows or PySide6 runtime available in the build environment; GUI syntax checked but visual behavior and MSVC build not verified. Windows uses CMake auto-discovery of Visual Studio rather than explicit vcvars64 invocation. A one-file Windows EXE build is configured in v0.1.2; check its CI status for actual Windows test results. No MSI installer or signing certificate is supplied. C executable is compiled locally from user codegen, not from this ZIP alone.
- **AC-13:** no Simulink baseline supplied, so no claim of equivalence. No baseline diff workflow implemented. Do not treat a synthetic PASS as model acceptance.
- No project persistence yet; select inputs after restarting. The harness protocol implements trace streaming to a CSV opened before samples, not retroactive export of prior samples. The implementation is a starting point for real-project integration, not production-certified software.
