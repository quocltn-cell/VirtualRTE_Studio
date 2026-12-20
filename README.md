# Virtual RTE Studio — v0.1.5

Desktop prototype of the VCU AUTOSAR virtual RTE and software integration test framework. The application C sources are read-only inputs; all generated artifacts go to a separate output directory. No MATLAB executable is used.

## Download and run (Windows x64)

**The portable executable is mirrored at the repository root after a verified release.** On the Code tab, open `VirtualRTE_Studio.exe` and select Download raw file, or use Code → Download ZIP to obtain source and the executable together. If a new build is pending, the last verified executable may still be present; check Releases for the version.

1. Download [VirtualRTE_Studio.exe](https://github.com/quocltn-cell/VirtualRTE_Studio/raw/refs/heads/main/VirtualRTE_Studio.exe) from the Code tab, or open [GitHub Releases](https://github.com/quocltn-cell/VirtualRTE_Studio/releases/latest).
2. If using Releases, download **VirtualRTE_Studio.exe** from Assets. For the sample codegen and testcases, use the source repository's `demo/` folder or download **VirtualRTE_Studio-demo.zip**.
3. Double-click the EXE. Python, Qt, NumPy and openpyxl are bundled; no Python installation or BAT file is required. The first launch may take longer while the EXE extracts its libraries. The EXE is unsigned.
4. Install CMake and a supported C compiler (Visual Studio 2022 C++ Desktop workload recommended) to compile the user's native VCU runtime. These are not needed merely to open the app.

The Windows workflow builds and tests the executable on every main commit. A new application version is published to Releases only after source regression and frozen GUI/native demo smoke tests pass. A build with an already published version retains the existing release. A separate workflow verifies the published EXE SHA-256 and mirrors it into the root of main without rebuilding or rewriting history. See [Actions](https://github.com/quocltn-cell/VirtualRTE_Studio/actions/workflows/windows-exe.yml) for build status. If the newest release is not available, use the latest successful build artifact.

## Use the tool

1. In **Setting**, select a codegen root and an independent output folder. For the optional demo, extract its ZIP and use `demo/codegen` and `demo_output` (a sibling, NOT inside codegen).
2. Press **Rebuild all** (Analyze → Generate → Build clean). Read the build log and verify the manifest/schedule.
3. Add `demo/testcases.xlsx`, `demo/common.xlsx` to their separate lists, and `demo/parameters.m` as parameter file. Click **Reload Testcase**, tick cases, **Import checked cases**. Or load `demo/testcases.json`.
4. In **Run Test**, select cases and click **Run Test**. Open **Data** for traces or **Gen Report** for HTML results. **Debug Selected** exports a replay script for Visual Studio. **Signals** supports Set/Force/Release, Watch, Step and Run.

Developer instructions for running from source and packaging locally are in [packaging/README.md](packaging/README.md). End users do not need those files.

UI style: light navy/teal, resizable panes, color-coded test outcomes, virtualized searchable cell table, trace plot and shared cursor. Long build/import/test operations use a worker thread. Live stepping uses synchronous IPC per sample (can block on a slow or hung executable); no automatic debugger attachment or cancellation is included.

## CLI (no GUI required)

From the source repository root (developer use only):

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

Tested in Linux with GCC 14.2, CMake, Python and openpyxl on the included synthetic project: nested compositions, fan-out, self-loop, prefix collisions between SWCs, Rte_Read/Write/IRead, t=0, 10/20 ms multi-rate, Excel delta timing and initial macro, parameter mapping, JSON, FAIL detection, force/release, range checks, unsupported RTE and missing connection rejection, stale fingerprint and missing macro. The v0.1.1 regression suite passed 10 tests; v0.1.2 Windows CI also completed the source and frozen smoke tests. This is not a verification against real VCU codegen.

### Important limitations / design decisions

- **Multi-instantiation:** repeated instances of one atomic C implementation are rejected. Their C globals must be isolated; this is NOT solved by only creating separate RTE cells. Real specification mentions 37 types / 42 instances, so this is a material gap before real-project acceptance. Need actual generated source and instance mapping to implement safe instance isolation without changing application source.
- **IRead:** implemented runnable-entry snapshots as required by §§6.4/7.4. The separate assertion that the value is always from the previous cycle is not equivalent; exact behavior depends on execution order. Configure and validate against the baseline. Derived order uses cross-SWC data flow; cycles produce explicit warnings and omit conflicting derived edges; intra-SWC EOC parsing covers direct reference forms, not all AUTOSAR timing schemas.
- **ARXML duplicates (v0.1.1):** split AR-PACKAGE fragments share one logical index. Identical named definitions (including timing, datatypes and SWCs) are retained once, ignoring XML formatting and generated UUID attributes only. Child order, other attributes and values must match. Conflicting definitions or object types stop analysis with both source paths; non-VFB conflicting definitions remain blocked. Since v0.1.4, VFB-TIMING is retained as separate timing fragments, with explicit EOC successor edges resolved by composition instance and runnable/prototype references. Equivalent fragments are deduplicated, different scopes are kept separate, conflicting executable mappings are errors, and unresolved references are reported as unverified. No arbitrary ordering is inferred from XML list order. Cyclic periodic EOC constraints block generation. Deduplicated definitions and both source files appear in the manifest and build log. Source ARXML files remain unchanged.
- **Port interfaces (v0.1.5):** missing P/R interface references are recovered only from consistent explicit data-element references in matching COM-SPECS. Missing, unsupported or ambiguous interfaces on unused, unconnected ports are reported without creating RTE cells. Connected or accessed unresolved ports block generation. Analyze can display the manifest even with build-blocking errors. See `port_diagnostics.json`, manifest and Build Log for component, port, interface and ARXML source. No guesses from short names or adjacent connectors.
- **Failure policy:** unresolved calls, unsupported APIs, malformed or mismatched connectors, and any *used* unverified cell block generation. This is deliberately stricter than allowing some builds with unresolved active ports. Unused unverified ports are reported and cannot be addressed by tests. No name-based connectivity is created. Source changes invalidate generation/build/test. Analysis is conservative and may reject unsupported ARXML variants or datatypes; scalar RTE only (array and structure declarations can be generated, aggregate RTE calls and aggregate text cell I/O are not implemented). C scanner is lexical, not a full compiler frontend; inspect real codegen for macro-expanded calls and alternate function signatures. Source-only C folders follow `<SWC>_autosar_rtw` convention.
- **Timing:** integer-microsecond scheduler. Excel/JSON events must align exactly to the GCD tick; no silent rounding. At each sample injections are applied before execution, then expectations are sampled. Testcase processes are independent; harness `reset` clears RTE state and invokes init but cannot generically reset arbitrary application globals inside a long-lived process. Live Reset restarts process. For text values only numeric and boolean signals are supported by the scalar runtime.
- **Toolchain/UI:** Windows CI passed the synthetic GUI/native demo smoke test in v0.1.2; real VCU codegen and broader interactive GUI behavior remain unverified. Windows uses CMake auto-discovery of Visual Studio rather than explicit vcvars64 invocation. One-file Windows EXE builds and versioned Releases are configured; check the current CI status for the latest results. No MSI installer or signing certificate is supplied. C executable is compiled locally from user codegen, not from this ZIP alone.
- **AC-13:** no Simulink baseline supplied, so no claim of equivalence. No baseline diff workflow implemented. Do not treat a synthetic PASS as model acceptance.
- No project persistence yet; select inputs after restarting. The harness protocol implements trace streaming to a CSV opened before samples, not retroactive export of prior samples. The implementation is a starting point for real-project integration, not production-certified software.
