# Studio Release Builds Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A GitHub Actions workflow on the studio's public fork that builds a Windows x86_64 zip and arm64 and x86_64 macOS dmgs (macOS 11+) from upstream `RB-4.1.X-VFX2025`, and publishes them on `studio-v*` tags.

**Architecture:** One new workflow, `release-builds.yml`, calls the existing composite actions `.github/actions/build-macos` and `build-windows` unchanged. Release logic lives in small Python 3.9-compatible scripts under `.github/release/`, unit-tested with pytest against captured tool output, plus three thin bash scripts that only run on CI: dependency build, macOS packaging, and the brew shim directory. Big Sur support is a workflow switch (`BIGSUR_FLOOR`). It's off for stage 1 and on for stage 2.

**Tech Stack:** GitHub Actions, Python 3 (stdlib only at runtime), pytest + PyYAML (tests only), actionlint + shellcheck (via `actionlint-py` and `shellcheck-py`), bash, macOS `otool`/`lipo`/`codesign`/`hdiutil`.

**Spec:** `docs/superpowers/specs/2026-12-10-release-builds-design.md`

## Global Constraints

- Branch: all work is committed on `studio/4.1` (based on `origin/RB-4.1.X-VFX2025`). Never push to `origin` (upstream ASWF).
- Never edit upstream-owned files: `cmake/`, `src/`, the existing `.github/workflows/*`, `.github/actions/*`. Upstream code changes only via `.github/release/patches/*.patch`, applied at build time.
- Build inputs (verbatim from `RB-4.1.X-VFX2025` CI):
  - Release, Qt `6.5.3` (short `6.5`), Python `3.11`, CMake `3.31.6`, VFX platform `CY2025`.
  - Windows only: MSVC component `14.40.17.10.x86.x64`, compiler `14.40.33807`.
- Runners: `windows-2022`, `macos-15` (arm64) and `macos-15-intel` (x86_64). Build jobs set `timeout-minutes: 360`.
- macOS minimum: `11.0`, set via `MACOSX_DEPLOYMENT_TARGET`, only when `BIGSUR_FLOOR == 'true'`.
- Tag pattern: `studio-v*`, format `studio-v<X.Y.Z>-<n>`. `<X.Y.Z>` must equal the tagged `CMakeLists.txt` version.
- Versions: for tags, the tag name minus `studio-` (e.g. `v4.1.0-1`); for dispatch runs, `<X.Y.Z>-dev-<sha7>`.
- Package names: `OpenRV-<version>-windows-x86_64.zip`, `OpenRV-<version>-macos-arm64.dmg`, `OpenRV-<version>-macos-x86_64.dmg`.
- Pin every third-party action to a full commit SHA, with the version in a comment:
  - `actions/checkout@de0fac2e4500dabe0009e67214ff5f5447ce83dd # v6.0.2`
  - `softprops/action-gh-release@a06a81a03ee405af7f2048a818ed3f03bbf83c7b # v2.5.0`
  - `actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7.0.2`
  - `actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333 # v8.0.2`
  - `actions/cache@55cc8345863c7cc4c66a329aec7e433d2d1c52a9 # v6.1.0`
- Python scripts must run on Python 3.9 (local dev box) and 3.11 (runners). Use `from __future__ import annotations` and stdlib only at runtime.
- Run tests with `python -m pytest .github/release/tests -q` from the repo root.
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Ask the user questions only through the AskUserQuestion tool.

## Review Focus

1. **A tag pointing at the wrong code**, e.g. `studio-v4.1.1-1` on a commit whose `CMakeLists.txt` says 4.1.0, or a malformed tag like `studio-4.1.0`. Expected: `prepare` fails before any multi-hour build starts, with a message naming both versions. (Task 1, `test_tag_version_mismatch_fails`, `test_malformed_tag_fails`)
2. **Re-running a tag whose GitHub Release already exists.** Expected: the assets get replaced, not an error and not duplicates. (Task 7, `test_publish_overwrites_and_is_tag_only`)
3. **App paths with spaces, symlinks inside frameworks, and non-Mach-O files with `.so`/`.dylib`-like names or Java `CAFEBABE` magic.** Expected: verify checks each real Mach-O exactly once and never crashes on these. (Task 4, `test_iter_skips_symlinks_and_handles_spaces`, `test_java_class_is_not_macho`)
4. **A build that dies before `cmake --install`,** e.g. a fatal ctest failure on macOS. Expected: verify still runs against the staged app and the report is uploaded. (Task 4, `test_resolve_app_falls_back_to_staged`; Task 7 `if: always()`)
5. **Empty patches directory, or a patch that no longer applies after an upstream rebase.** Expected: empty is a silent no-op; a stale patch fails the job naming the file. (Task 2, `test_empty_dir_is_noop`, `test_failing_patch_names_file`)

---

## File Structure

```
.github/release/
  release_meta.py          # version computation + release-notes rendering (Task 1)
  apply_patches.py         # build-time patch application (Task 2)
  patches/.gitkeep         # empty patch dir (Task 2)
  shim/brew                # brew --prefix redirect for Python's build (Task 3)
  verify_macos.py          # Mach-O minos/linkage gate (Task 4)
  package_windows.py       # zip + VC++ runtime bundling (Task 5)
  package-macos.sh         # ad-hoc sign + dmg (Task 5)
  build-bigsur-deps.sh     # static xz/readline/Tcl/Tk at 11.0 (Task 6)
  requirements-test.txt    # pytest, pyyaml, actionlint-py, shellcheck-py (Task 1)
  README.md                # operator + artist docs (Task 7)
  tests/
    conftest.py            # puts .github/release on sys.path; fixture dir helper (Task 1)
    fixtures/              # captured otool/lipo/DYLD output (Task 4)
    test_release_meta.py, test_apply_patches.py, test_brew_shim.py,
    test_verify_macos.py, test_package_windows.py, test_workflow.py
.github/workflows/release-builds.yml   # the workflow (Task 7)
```

---

### Task 1: Release metadata (version + notes) and test scaffolding

**Files:**
- Create: `.github/release/release_meta.py`, `.github/release/requirements-test.txt`, `.github/release/tests/conftest.py`
- Test: `.github/release/tests/test_release_meta.py`

**Interfaces:**
- Produces:
  - `upstream_version(cmakelists_text: str) -> str`: returns `"4.1.0"` from the `SET(RV_MAJOR_VERSION "4" …)`, `RV_MINOR_VERSION` and `RV_REVISION_NUMBER` lines. Raises `ValueError` if any of them is missing.
  - `compute_version(ref_type: str, ref_name: str, sha: str, upstream: str) -> str`. Raises `ValueError` on a bad tag.
  - `render_notes(version: str, upstream: str, upstream_branch: str, sha: str, patches: list[str]) -> str`.
  - CLI `python release_meta.py version --ref-type T --ref-name N --sha S --cmakelists PATH`. It prints `version=…` and `upstream_version=…`, appends both to `$GITHUB_OUTPUT` when set, and exits 1 with the error message on `ValueError`.
  - CLI `python release_meta.py notes --version V --upstream-version U --upstream-branch B --sha S --patch-dir DIR --out FILE`. Patches are the sorted `*.patch` names in DIR.
- `requirements-test.txt` pins: `pytest==8.4.2`, `pyyaml==6.0.2`, `actionlint-py==1.7.12.25`, `shellcheck-py==0.10.0.1`. Check that the shellcheck-py version exists on PyPI; if not, use its latest.

- [ ] **Step 1: Write the failing tests**

```python
CMAKE = 'SET(RV_MAJOR_VERSION "4" CACHE STRING "x")\nSET(RV_MINOR_VERSION "1" CACHE STRING "x")\nSET(RV_REVISION_NUMBER "0" CACHE STRING "x")\n'

def test_upstream_version():
    assert upstream_version(CMAKE) == "4.1.0"

def test_upstream_version_missing_raises():
    with pytest.raises(ValueError): upstream_version('SET(RV_MAJOR_VERSION "4")')

def test_tag_version():
    assert compute_version("tag", "studio-v4.1.0-1", "a"*40, "4.1.0") == "v4.1.0-1"

def test_dispatch_version():
    assert compute_version("branch", "studio/4.1", "1a2b3c4d5e"+"0"*30, "4.1.0") == "4.1.0-dev-1a2b3c4"

def test_tag_version_mismatch_fails():
    with pytest.raises(ValueError, match=r"4\.1\.1.*4\.1\.0"):
        compute_version("tag", "studio-v4.1.1-1", "a"*40, "4.1.0")

@pytest.mark.parametrize("tag", ["studio-4.1.0", "studio-v4.1.0", "v4.1.0", "studio-v4.1-1"])
def test_malformed_tag_fails(tag):
    with pytest.raises(ValueError): compute_version("tag", tag, "a"*40, "4.1.0")

def test_notes_contents():
    n = render_notes("v4.1.0-1", "4.1.0", "RB-4.1.X-VFX2025", "f"*40, ["0001-fix.patch"])
    for s in ["v4.1.0-1", "4.1.0", "RB-4.1.X-VFX2025", "f"*40, "Qt 6.5.3", "Python 3.11", "CY2025",
              "macOS 11", "0001-fix.patch", "xattr -dr com.apple.quarantine", "More info", "Run anyway"]:
        assert s in n

def test_notes_no_patches():
    assert "Build-time patches: none" in render_notes("v", "4.1.0", "b", "s", [])

def test_cli_version_writes_github_output(tmp_path, monkeypatch):
    out = tmp_path / "out"; cm = tmp_path / "CMakeLists.txt"; cm.write_text(CMAKE)
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    assert main(["version", "--ref-type", "tag", "--ref-name", "studio-v4.1.0-2", "--sha", "a"*40, "--cmakelists", str(cm)]) == 0
    assert "version=v4.1.0-2\n" in out.read_text() and "upstream_version=4.1.0\n" in out.read_text()
```

`conftest.py` inserts `Path(__file__).parents[1]` into `sys.path` and provides `fixtures_dir` (a `Path` fixture pointing at `tests/fixtures`).

- [ ] **Step 2: Run the tests and confirm they fail.** `python -m pip install -r .github/release/requirements-test.txt` then `python -m pytest .github/release/tests/test_release_meta.py -q`. Expected: errors on the import of `release_meta`.
- [ ] **Step 3: Implement `release_meta.py` per the Interfaces block.** The tag regex is `^studio-v(\d+\.\d+\.\d+)-(\d+)$`. `main(argv: list[str] | None = None) -> int` uses argparse subcommands. The notes are Markdown with these sections:
  - Build: upstream version, branch, commit, Qt, Python, VFX platform, "Minimum macOS: 11.0 (Big Sur)".
  - Build-time patches: the list, or "none".
  - Installing: macOS says right-click › Open on first launch, or `xattr -dr com.apple.quarantine /Applications/RV.app`. Windows says unzip, then SmartScreen › More info › Run anyway.
- [ ] **Step 4: Run the tests and confirm they pass.** Same command. Expected: all pass.
- [ ] **Step 5: Commit.** `git add .github/release && git commit -m "feat(release): version and release-notes metadata script"`

---

### Task 2: Build-time patch application

**Files:**
- Create: `.github/release/apply_patches.py`, `.github/release/patches/.gitkeep`
- Test: `.github/release/tests/test_apply_patches.py`

**Interfaces:**
- Produces:
  - `list_patches(patch_dir: Path) -> list[Path]`: `*.patch` sorted by name.
  - `apply_patches(patch_dir: Path, repo_root: Path) -> list[str]`: applies each patch in order with `git apply --index --whitespace=nowarn`. Returns the applied names. On the first failure it rolls back the already-applied patches, so nothing is half-applied, and raises `PatchError(name, stderr)` naming the failing patch.
  - CLI `python apply_patches.py PATCH_DIR [--repo-root .]`. It prints `Applied: <name>` per patch, or `No build-time patches.`; exits 1 with `::error::Patch <name> does not apply: …` on failure.

- [ ] **Step 1: Write the failing tests.** Each test builds a throwaway git repo in `tmp_path`: `git init`, commit `a.txt` containing `hello\n`, and config `user.email`/`user.name` locally.

```python
def test_empty_dir_is_noop(repo, tmp_path):
    d = tmp_path / "p"; d.mkdir(); (d / ".gitkeep").touch()
    assert apply_patches(d, repo) == []

def test_applies_in_name_order(repo, tmp_path):
    # 0001 changes hello->hi, 0002 changes hi->hey (0002 only applies after 0001)
    ...
    assert apply_patches(d, repo) == ["0001-a.patch", "0002-b.patch"]
    assert (repo / "a.txt").read_text() == "hey\n"

def test_failing_patch_names_file(repo, tmp_path):
    # 0001 valid, 0002 targets text that doesn't exist
    with pytest.raises(PatchError) as e: apply_patches(d, repo)
    assert e.value.name == "0002-bad.patch"
    assert (repo / "a.txt").read_text() == "hello\n"   # nothing half-applied
```

Generate the patch files in the test with `git diff`. Don't hand-write hunks.

- [ ] **Step 2: Run the tests and confirm they fail.** `python -m pytest .github/release/tests/test_apply_patches.py -q`. Expected: ImportError.
- [ ] **Step 3: Implement `apply_patches.py`.** Apply the patches in order with `git apply --index --whitespace=nowarn`. When one fails, roll back the earlier ones with `git reset -q && git checkout -- .`, then raise `PatchError`.- [ ] **Step 4: Run the tests and confirm they pass.** Same command. Expected: all pass.
- [ ] **Step 5: Commit.** `git commit -m "feat(release): build-time patch applier"`

---

### Task 3: brew shim

**Files:**
- Create: `.github/release/shim/brew`. It's a Python script with shebang `#!/usr/bin/env python3`, committed with the executable bit via `git update-index --chmod=+x`.
- Test: `.github/release/tests/test_brew_shim.py`. It loads the module with `importlib.machinery.SourceFileLoader("brew_shim", path)`.

**Interfaces:**
- Produces:
  - `MAPPED = ("readline", "tcl-tk@8", "xz", "python-tk")`
  - `route(argv: list[str], prefix: str | None) -> str | None`: returns `prefix` when argv is exactly `["--prefix", <one of MAPPED>]` and `prefix` is set; otherwise returns `None`, meaning pass through.
  - `find_real_brew(path_env: str, self_dir: str) -> str`: the first executable `brew` on `PATH` whose directory isn't `self_dir`. Raises `FileNotFoundError` if there's none.
  - At runtime it reads env `BIGSUR_DEPS_PREFIX`. It prints the prefix and exits 0, or `os.execv`s the real brew with the original argv.

- [ ] **Step 1: Write the failing tests.**

```python
@pytest.mark.parametrize("f", ["readline", "tcl-tk@8", "xz", "python-tk"])
def test_mapped(f): assert route(["--prefix", f], "/p") == "/p"
@pytest.mark.parametrize("argv", [["--prefix"], ["--prefix", "openssl@3"], ["install", "xz"], ["--prefix", "xz", "--installed"]])
def test_passthrough(argv): assert route(argv, "/p") is None
def test_no_prefix_env_passthrough(): assert route(["--prefix", "xz"], None) is None
def test_find_real_brew_skips_self(tmp_path):
    shim = tmp_path/"shim"; real = tmp_path/"real"; shim.mkdir(); real.mkdir()
    for d in (shim, real): p = d/"brew"; p.write_text("#!/bin/sh\n"); p.chmod(0o755)
    assert find_real_brew(os.pathsep.join([str(shim), str(real)]), str(shim)) == str(real/"brew")
```

  On Windows, `os.access(X_OK)` is true for any existing file. The test only needs existence plus the directory skip, so check with `Path.is_file()` and, on POSIX, `os.access(p, os.X_OK)`.
- [ ] **Step 2: Run the tests and confirm they fail.** `python -m pytest .github/release/tests/test_brew_shim.py -q`
- [ ] **Step 3: Implement `shim/brew` per the Interfaces block.** Guard the runtime code with `if __name__ == "__main__":`.
- [ ] **Step 4: Run the tests and confirm they pass.**
- [ ] **Step 5: Commit.** `git add --chmod=+x .github/release/shim/brew && git commit -m "feat(release): brew --prefix shim for Big Sur Python deps"`

---

### Task 4: macOS verify gate

**Files:**
- Create: `.github/release/verify_macos.py`
- Create: `.github/release/tests/fixtures/otool_thin_ok.txt`, `otool_fat_mixed.txt`, `otool_homebrew.txt`, `dyld_python.txt`
- Test: `.github/release/tests/test_verify_macos.py`

**Interfaces:**
- Produces:
  - `@dataclass MachOInfo: minos: list[str]; dylibs: list[str]; rpaths: list[str]`
  - `parse_otool_l(text: str) -> MachOInfo`: parses `otool -arch all -l` output.
    - `minos` comes from each `LC_BUILD_VERSION` (`minos X`) and `LC_VERSION_MIN_MACOSX` (`version X`), one per architecture slice.
    - `dylibs` comes from `LC_LOAD_DYLIB`, `LC_LOAD_WEAK_DYLIB`, `LC_REEXPORT_DYLIB` and `LC_LOAD_UPWARD_DYLIB` (`name <path> (offset N)`). Exclude `LC_ID_DYLIB`.
    - `rpaths` comes from `LC_RPATH` (`path <p> (offset N)`).
  - `version_tuple(v: str) -> tuple[int, ...]`: `"11"` → `(11, 0)`, `"10.15"` → `(10, 15)`, `"11.0.1"` → `(11, 0, 1)`.
  - `check_info(rel: str, info: MachOInfo, max_minos: str, forbidden: list[str]) -> list[str]`: one message per offense, each starting with `rel`.
    - Offenses: any `minos` above `max_minos`; any dylib not starting with `ALLOWED_DYLIB_PREFIXES = ("@rpath/", "@loader_path/", "@executable_path/", "/usr/lib/", "/System/")`; any rpath starting with a `forbidden` prefix.
  - `is_macho(path: Path) -> bool`: magic `feedface`, `feedfacf`, `cefaedfe`, `cffaedfe`, or `cafebabe`. For `cafebabe`, the next big-endian uint32 must be `< 45`; Java class files carry a major version of 45 or more there.
  - `iter_macho(app: Path) -> Iterator[Path]`: `os.walk(followlinks=False)`; skip symlinks; yield files where `is_macho` is true.
  - `archs_ok(lipo_archs_output: str, arch: str) -> bool`
  - `python_load_offenses(dyld_output: str, forbidden: list[str]) -> list[str]`: parses `DYLD_PRINT_LIBRARIES` lines (`dyld[pid]: <path>` and the older `dyld: loaded: <path>`) and flags paths under `forbidden`.
  - `find_bundled_python(app: Path) -> Path | None`: `Contents/MacOS/python3`, else `Contents/MacOS/python3.N` (OpenRV stages Python's `bin/` into `RV_STAGE_BIN_DIR`). A symlink counts only if it resolves inside the app. (Corrected after the final review.)
  - `resolve_app(primary: Path, fallback: Path) -> Path | None`
  - CLI `python verify_macos.py --app _install/RV.app --fallback-app _build/stage/app/RV.app --arch {arm64,x86_64} --max-minos 11.0 --workspace "$GITHUB_WORKSPACE" --report verify-report.txt [--report-only]`.
    - It runs `otool -arch all -l`, `lipo -archs` and the bundled-python import check: `python3 -c "import lzma, readline, tkinter, ssl, sqlite3"` with `DYLD_PRINT_LIBRARIES=1`, capturing stderr.
    - It writes every offense to the report (the first line is the app path used and the totals) and prints them as `::error::`, or `::warning::` with `--report-only`.
    - Exit codes: 0 if clean or `--report-only`, 1 if there are offenses, 2 if no app was found (this applies even with `--report-only`).
    - `forbidden` = `["/opt/homebrew", "/usr/local", "/Users/", <workspace>]`.

- [ ] **Step 1: Write the fixtures.** Use real `otool` output shape. For example, a slice header looks like `RV.app/Contents/MacOS/RV (architecture arm64):`, followed by `Load command N` blocks with `cmd LC_BUILD_VERSION` / `platform 1` / `minos 11.0` / `sdk 15.2`. The fixtures:
  - `otool_thin_ok.txt`: one slice, minos 11.0, dylibs `@rpath/QtCore.framework/Versions/A/QtCore` and `/usr/lib/libSystem.B.dylib`, an `LC_ID_DYLIB` of `/Users/runner/work/x/libfoo.dylib`, and rpath `@loader_path/../lib`.
  - `otool_fat_mixed.txt`: an x86_64 slice with `LC_VERSION_MIN_MACOSX` `version 10.13`, and an arm64 slice with `LC_BUILD_VERSION` `minos 15.0`.
  - `otool_homebrew.txt`: minos 11.0, dylib `/opt/homebrew/opt/xz/lib/liblzma.5.dylib`, rpath `/usr/local/lib`.
  - `dyld_python.txt`: lines for `/usr/lib/libSystem.B.dylib`, an `@rpath`-resolved app path, and `/usr/local/opt/gettext/lib/libintl.8.dylib`.
- [ ] **Step 2: Write the failing tests.**

```python
F = ["/opt/homebrew", "/usr/local", "/Users/", "/ws"]
def test_thin_ok(fixtures_dir):
    i = parse_otool_l((fixtures_dir/"otool_thin_ok.txt").read_text())
    assert i.minos == ["11.0"] and "/Users/runner/work/x/libfoo.dylib" not in i.dylibs
    assert check_info("RV", i, "11.0", F) == []
def test_fat_reports_newer_slice(fixtures_dir):
    i = parse_otool_l((fixtures_dir/"otool_fat_mixed.txt").read_text())
    assert sorted(i.minos) == ["10.13", "15.0"]
    errs = check_info("lib", i, "11.0", F); assert len(errs) == 1 and "15.0" in errs[0]
def test_homebrew_offenses(fixtures_dir):
    errs = check_info("m.so", parse_otool_l((fixtures_dir/"otool_homebrew.txt").read_text()), "11.0", F)
    assert any("/opt/homebrew/opt/xz" in e for e in errs) and any("/usr/local/lib" in e for e in errs)
def test_version_tuple(): assert version_tuple("11") == version_tuple("11.0") < version_tuple("11.0.1") < version_tuple("12")
def test_java_class_is_not_macho(tmp_path):
    p = tmp_path/"A.class"; p.write_bytes(bytes.fromhex("cafebabe00000034")); assert not is_macho(p)
def test_fat_and_thin_magic(tmp_path):
    for hx in ("cafebabe00000002", "cffaedfe07000001"):
        p = tmp_path/hx; p.write_bytes(bytes.fromhex(hx)); assert is_macho(p)
def test_iter_skips_symlinks_and_handles_spaces(tmp_path):
    d = tmp_path/"RV.app/Contents/Frameworks/Qt WebEngine Helper.app"; d.mkdir(parents=True)
    real = d/"helper bin"; real.write_bytes(bytes.fromhex("cffaedfe07000001"))
    (d/"script.so").write_text("#!/bin/sh\n")
    if hasattr(os, "symlink"):
        try: os.symlink(real, d/"link")
        except OSError: pass  # Windows without symlink privilege
    assert list(iter_macho(tmp_path/"RV.app")) == [real]
def test_archs_ok(): assert archs_ok("x86_64 arm64\n", "arm64") and not archs_ok("x86_64\n", "arm64")
def test_python_loads(fixtures_dir):
    errs = python_load_offenses((fixtures_dir/"dyld_python.txt").read_text(), F)
    assert len(errs) == 1 and "libintl" in errs[0]
def test_resolve_app_falls_back_to_staged(tmp_path):
    fb = tmp_path/"stage/RV.app"; fb.mkdir(parents=True)
    assert resolve_app(tmp_path/"missing/RV.app", fb) == fb
    assert resolve_app(tmp_path/"missing", tmp_path/"also-missing") is None
def test_cli_no_app_exits_2_even_report_only(tmp_path):
    assert main(["--app", str(tmp_path/"x"), "--fallback-app", str(tmp_path/"y"), "--arch", "arm64",
                 "--max-minos", "11.0", "--workspace", "/ws", "--report", str(tmp_path/"r.txt"), "--report-only"]) == 2
```

- [ ] **Step 3: Run the tests and confirm they fail.** `python -m pytest .github/release/tests/test_verify_macos.py -q`
- [ ] **Step 4: Implement `verify_macos.py` per the Interfaces block.** Keep subprocess calls in `main` and small helpers, so the parsing functions stay pure.
- [ ] **Step 5: Run all the tests and confirm they pass.** `python -m pytest .github/release/tests -q`
- [ ] **Step 6: Commit.** `git commit -m "feat(release): macOS deployment-target and linkage verify gate"`

---

### Task 5: Packaging (Windows zip + VC++ runtime; macOS sign + dmg)

**Files:**
- Create: `.github/release/package_windows.py`, `.github/release/package-macos.sh` (executable bit)
- Test: `.github/release/tests/test_package_windows.py`

**Interfaces:**
- Produces:
  - `CRT_DLLS = ("vcruntime140.dll", "vcruntime140_1.dll", "msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "concrt140.dll")`
  - `ensure_crt(bin_dir: Path, crt_root: Path | None) -> list[str]`: for each DLL in `CRT_DLLS` missing from `bin_dir`, copies it from the newest `crt_root/x64/Microsoft.VC14*.CRT/` that has it. Returns the copied names. If `crt_root` is missing and `vcruntime140.dll` or `msvcp140.dll` is absent, it prints `::warning::VC++ runtime not bundled; artists need the VC++ 2015-2022 x64 redistributable` and returns `[]`.
  - `make_zip(install_dir: Path, version: str, out_dir: Path) -> Path`: writes `out_dir/OpenRV-<version>-windows-x86_64.zip`, whose single top-level folder is `OpenRV-<version>/`, holding the contents of `install_dir`. Uses `zipfile` with `ZIP_DEFLATED`.
  - CLI `python package_windows.py --install-dir _install --version V --out dist [--crt-root DIR]`. It calls `ensure_crt(install_dir/"bin", crt_root)`, then `make_zip`, and prints the zip path.
  - `package-macos.sh <app> <version> <arch> <out_dir>` runs, with `set -euo pipefail` and every path quoted:
    1. `codesign --force --deep --sign - "<app>"`
    2. `codesign --verify --deep --strict --verbose=2 "<app>"`
    3. stage `RV.app` and an `Applications -> /Applications` symlink in a temp dir
    4. `hdiutil create -volname "OpenRV <version>" -srcfolder <tmp> -format UDZO -ov "<out_dir>/OpenRV-<version>-macos-<arch>.dmg"`
    5. print the dmg path

- [ ] **Step 1: Write the failing tests.**

```python
def test_ensure_crt_copies_missing(tmp_path):
    b = tmp_path/"bin"; b.mkdir(); (b/"msvcp140.dll").write_text("app")
    old = tmp_path/"crt/x64/Microsoft.VC142.CRT"; new = tmp_path/"crt/x64/Microsoft.VC143.CRT"
    for d in (old, new): d.mkdir(parents=True); [ (d/n).write_text(d.name) for n in CRT_DLLS ]
    copied = ensure_crt(b, tmp_path/"crt")
    assert "msvcp140.dll" not in copied and "vcruntime140.dll" in copied
    assert (b/"vcruntime140.dll").read_text() == "Microsoft.VC143.CRT"
    assert (b/"msvcp140.dll").read_text() == "app"
def test_ensure_crt_no_root_warns(tmp_path, capsys):
    b = tmp_path/"bin"; b.mkdir()
    assert ensure_crt(b, None) == [] and "::warning::" in capsys.readouterr().out
def test_make_zip_layout(tmp_path):
    inst = tmp_path/"_install"; (inst/"bin").mkdir(parents=True); (inst/"bin/rv.exe").write_text("x")
    z = make_zip(inst, "v4.1.0-1", tmp_path/"dist")
    assert z.name == "OpenRV-v4.1.0-1-windows-x86_64.zip"
    assert zipfile.ZipFile(z).namelist() == ["OpenRV-v4.1.0-1/bin/rv.exe"]
```

- [ ] **Step 2: Run the tests and confirm they fail.** `python -m pytest .github/release/tests/test_package_windows.py -q`
- [ ] **Step 3: Implement `package_windows.py` and `package-macos.sh` per the Interfaces block.**
- [ ] **Step 4: Run the tests and shellcheck, and confirm they pass.** `python -m pytest .github/release/tests -q && shellcheck .github/release/package-macos.sh`. Expected: tests pass and shellcheck prints nothing.
- [ ] **Step 5: Commit.** `git add --chmod=+x .github/release/package-macos.sh && git commit -m "feat(release): Windows zip and macOS dmg packaging"`

---

### Task 6: Big Sur Python dependencies builder

**Files:**
- Create: `.github/release/build-bigsur-deps.sh` (executable bit)

**Interfaces:**
- Consumes: env `MACOSX_DEPLOYMENT_TARGET` (required; the script exits 1 if it's unset).
- Produces: `build-bigsur-deps.sh <prefix>` populates `<prefix>/{include,lib,lib/pkgconfig}` with static `liblzma.a`, `libreadline.a`, `libhistory.a`, `libtcl8.6.a`, `libtk8.6.a` (plus their stub libraries) and `tcl.pc`/`tk.pc`. There must be no `*.dylib` in `<prefix>/lib`. Task 7 consumes this prefix through env `BIGSUR_DEPS_PREFIX` and the brew shim.

This script only runs on macOS runners. Its test is the stage-2 CI run in Task 9, plus the self-check at its end.

- [ ] **Step 1: Write the script.**
  - Pin versions at the top: `XZ_VERSION`, `READLINE_VERSION`, `TCLTK_VERSION`. Use the current versions of Homebrew's `xz`, `readline` and `tcl-tk@8` formulae; look them up at formulae.brew.sh at implementation time and record them in a comment.
  - Download from the upstream sources (tukaani-project/xz GitHub releases, ftp.gnu.org/gnu/readline, and the SourceForge `tcl` project) and verify a pinned SHA-256 for each tarball.
  - Configure each with `--prefix=<prefix> --disable-shared --enable-static`, passing `CFLAGS="-mmacosx-version-min=$MACOSX_DEPLOYMENT_TARGET -O2"`.
    - xz: `--disable-doc --disable-xz --disable-xzdec --disable-lzmadec --disable-lzmainfo --disable-scripts`.
    - readline: links against the SDK's ncurses, which is a `/usr/lib` system library.
    - Tcl: `unix/configure`. Tk: `unix/configure --enable-aqua --with-tcl=<prefix>/lib`.
  - Run `make -j"$(sysctl -n hw.ncpu)" && make install`.
  - Static linking needs the private libraries public. Rewrite the `Libs:` lines in `tk.pc` and `tcl.pc` to append their `Libs.private` contents (Tk: `-framework Cocoa -framework Carbon -framework IOKit -framework QuartzCore`, plus Tcl's `-lz -lpthread -framework CoreFoundation`).
- [ ] **Step 2: Add the self-check at the end of the script.** It fails if:
  - any `*.dylib` exists in `<prefix>/lib`;
  - `otool -l` on any member object, extracted with `ar -x` from each `.a` into a temp dir, reports a `minos` or `version` greater than `$MACOSX_DEPLOYMENT_TARGET`. Reuse `verify_macos.py`'s `parse_otool_l`/`version_tuple` through `python3 -c "import sys; sys.path.insert(0, '.github/release'); …"`.
- [ ] **Step 3: Run shellcheck.** `shellcheck .github/release/build-bigsur-deps.sh`. Expected: no output.
- [ ] **Step 4: Commit.** `git add --chmod=+x .github/release/build-bigsur-deps.sh && git commit -m "feat(release): static Big Sur builds of xz, readline, Tcl/Tk"`

---

### Task 7: The workflow, its structural test, and the README

**Files:**
- Create: `.github/workflows/release-builds.yml`, `.github/release/README.md`
- Test: `.github/release/tests/test_workflow.py` (PyYAML; note that YAML parses the key `on` as `True`)

**Interfaces:**
- Consumes: every CLI from Tasks 1–6, exactly as their Interfaces blocks define them.
- Workflow layout (this is the contract `test_workflow.py` pins):
  - `name: Studio Release Builds`
  - `on:`
    - `push.tags: ["studio-v*"]`
    - `workflow_dispatch.inputs.skip_deps_cache`: type `choice`, options `['false', 'true']`, default `'false'`
  - Top-level `permissions: {contents: read}`.
  - `concurrency: {group: release-builds-${{ github.ref }}, cancel-in-progress: false}`.
  - Top-level `env`:
    - `BIGSUR_FLOOR: 'false'` (Task 9 flips it to `'true'`)
    - `MACOS_MIN_VERSION: '11.0'`
    - `UPSTREAM_BRANCH: RB-4.1.X-VFX2025`
  - **`prepare`** (ubuntu-latest):
    1. checkout
    2. `pip install -r .github/release/requirements-test.txt`
    3. `python -m pytest .github/release/tests -q`
    4. `actionlint`
    5. `shellcheck .github/release/*.sh`
    6. `python .github/release/release_meta.py version --ref-type "$GITHUB_REF_TYPE" --ref-name "$GITHUB_REF_NAME" --sha "$GITHUB_SHA" --cmakelists CMakeLists.txt` (id `meta`)
    - `outputs: {version, upstream_version}` come from `meta`.
  - **`windows`** (windows-2022, `needs: prepare`, `timeout-minutes: 360`):
    1. checkout with `submodules: recursive`
    2. `python .github/release/apply_patches.py .github/release/patches` (shell bash)
    3. `uses: ./.github/actions/build-windows`, with the Global Constraints inputs
    4. `python .github/release/package_windows.py --install-dir _install --version ${{ needs.prepare.outputs.version }} --out dist --crt-root "$env:VCToolsRedistDir"` (shell pwsh)
    5. upload artifact `pkg-windows-x86_64` (`dist/*.zip`, `if-no-files-found: error`)
  - **`macos`** (`needs: prepare`, `timeout-minutes: 360`, `strategy.fail-fast: false`; matrix `include`: `{os: macos-15, arch: arm64}` and `{os: macos-15-intel, arch: x86_64}`):
    1. checkout with `submodules: recursive`
    2. apply patches (`python3`)
    3. If `env.BIGSUR_FLOOR == 'true'`: append `MACOSX_DEPLOYMENT_TARGET=${{ env.MACOS_MIN_VERSION }}` and `BIGSUR_DEPS_PREFIX=${{ runner.temp }}/bigsur-deps` to `$GITHUB_ENV`.
    4. If floor: `actions/cache` with `path: ${{ runner.temp }}/bigsur-deps` and `key: bigsur-deps-${{ matrix.arch }}-${{ hashFiles('.github/release/build-bigsur-deps.sh') }}` (id `depscache`).
    5. If floor and `steps.depscache.outputs.cache-hit != 'true'`: `bash .github/release/build-bigsur-deps.sh "$BIGSUR_DEPS_PREFIX"`.
    6. If floor: `echo "$GITHUB_WORKSPACE/.github/release/shim" >> "$GITHUB_PATH"`.
    7. `uses: ./.github/actions/build-macos` (id `build`, `continue-on-error: true`), with the Global Constraints inputs, `arch-type: ${{ matrix.arch }}` and `skip_deps_cache: ${{ inputs.skip_deps_cache || 'false' }}`.
    8. Verify (id `verify`, `if: always()`, `continue-on-error: true`): the `verify_macos.py` CLI. `--max-minos` is `${{ env.MACOS_MIN_VERSION }}`, and `--report-only` is added when `BIGSUR_FLOOR != 'true'`.
    9. Package (`if: steps.build.outcome == 'success'`): `bash .github/release/package-macos.sh _install/RV.app "${{ needs.prepare.outputs.version }}" "${{ matrix.arch }}" dist`.
    10. Upload `pkg-macos-${{ matrix.arch }}` (`dist/*.dmg`, `if: steps.build.outcome == 'success'`).
    11. Upload `verify-macos-${{ matrix.arch }}` (`verify-report.txt`, `if: always()`, `if-no-files-found: warn`).
    12. A final step (`if: always()`) that exits 1 when `steps.build.outcome != 'success'`, or when `steps.verify.outcome != 'success'` and the floor is on.
  - **`publish`** (ubuntu-latest, `needs: [prepare, windows, macos]`, `if: startsWith(github.ref, 'refs/tags/studio-v')`, `permissions: {contents: write}`):
    1. checkout
    2. download-artifact with `pattern: pkg-*`, `merge-multiple: true`, `path: dist`
    3. `cd dist && sha256sum * > SHA256SUMS.txt`
    4. `release_meta.py notes … --out notes.md`
    5. `softprops/action-gh-release` with `tag_name: ${{ github.ref_name }}`, `name: OpenRV ${{ needs.prepare.outputs.version }}`, `body_path: notes.md`, `files: dist/*`, `overwrite_files: true`, `draft: false`, `prerelease: false`. Confirm `overwrite_files` exists in that action version's `action.yml` at the pinned SHA. If it doesn't, find the equivalent input there and use it.

- [ ] **Step 1: Write the failing test `test_workflow.py`.**

```python
WF = yaml.safe_load((ROOT/".github/workflows/release-builds.yml").read_text())
ON = WF.get("on", WF.get(True))
def test_triggers():
    assert ON["push"] == {"tags": ["studio-v*"]}
    assert ON["workflow_dispatch"]["inputs"]["skip_deps_cache"]["default"] == "false"
def test_least_privilege():
    assert WF["permissions"] == {"contents": "read"}
    assert all("permissions" not in j for n, j in WF["jobs"].items() if n != "publish")
def test_publish_overwrites_and_is_tag_only():
    p = WF["jobs"]["publish"]
    assert p["permissions"] == {"contents": "write"} and "refs/tags/studio-v" in p["if"]
    rel = next(s for s in p["steps"] if s.get("uses", "").startswith("softprops/action-gh-release@"))
    assert rel["with"]["overwrite_files"] is True and rel["with"]["tag_name"] == "${{ github.ref_name }}"
def test_all_actions_pinned():
    for j in WF["jobs"].values():
        for s in j.get("steps", []):
            u = s.get("uses", "")
            if u and not u.startswith("./"): assert re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", u), u
def test_matrix_and_timeouts():
    inc = WF["jobs"]["macos"]["strategy"]["matrix"]["include"]
    assert {(i["os"], i["arch"]) for i in inc} == {("macos-15", "arm64"), ("macos-15-intel", "x86_64")}
    assert WF["jobs"]["windows"]["runs-on"] == "windows-2022"
    assert all(WF["jobs"][j]["timeout-minutes"] == 360 for j in ("windows", "macos"))
def test_build_inputs_match_upstream_ci():
    w = next(s for s in WF["jobs"]["windows"]["steps"] if s.get("uses") == "./.github/actions/build-windows")["with"]
    assert (w["qt-version"], w["python-version"], w["cmake-version"], w["vfx-platform"], w["msvc-component"], w["msvc-compiler"]) == \
           ("6.5.3", "3.11", "3.31.6", "CY2025", "14.40.17.10.x86.x64", "14.40.33807")
    m = next(s for s in WF["jobs"]["macos"]["steps"] if s.get("uses") == "./.github/actions/build-macos")["with"]
    assert (m["qt-version"], m["qt-version-short"], m["build-type"]) == ("6.5.3", "6.5", "Release")
def test_floor_switch():
    assert WF["env"]["MACOS_MIN_VERSION"] == "11.0" and WF["env"]["BIGSUR_FLOOR"] in ("true", "false")
```

- [ ] **Step 2: Run the test and confirm it fails.** `python -m pytest .github/release/tests/test_workflow.py -q`. Expected: FileNotFoundError.
- [ ] **Step 3: Write `release-builds.yml` per the layout above.**
- [ ] **Step 4: Run the tests and the linters, and confirm they pass.** `python -m pytest .github/release/tests -q && actionlint .github/workflows/release-builds.yml`. Expected: all tests pass and actionlint prints nothing.
- [ ] **Step 5: Write `.github/release/README.md`** with these sections:
  - **Cutting a release:** do a manual run on `studio/4.1` first, then `git tag studio-v<X.Y.Z>-<n> && git push <fork> <tag>`.
  - **Syncing with upstream:** `git fetch origin && git rebase origin/RB-4.1.X-VFX2025`, then push with `--force-with-lease` to the fork, then do a manual run.
  - **Cache invalidation rule:** the four triggers from the spec, plus `gh cache list -R <fork>` and `gh cache delete <key> -R <fork>` for the `macos-*-CY2025-*-dependencies` keys.
  - **Adding a build-time patch:** make the change in a scratch checkout, `git diff > .github/release/patches/NNNN-why.patch`, and start the patch with a header comment giving the reason.
  - **Moving to a new upstream release line.**
  - **Artist install notes:** the same text as the release body.
  - **Known limits:** Big Sur is below upstream's macOS 13 floor; `macos-15-intel` is supported until about August 2027; Qt 6.5 LTS ended on 2026-03-30; Tkinter imports but can't open windows.
- [ ] **Step 6: Commit.** `git add .github && git commit -m "feat(release): studio release-builds workflow and operator README"`

---

### Task 8: Stage 1 on the fork: pipeline and timings (needs the user)

**Interfaces:** Consumes the whole workflow from Task 7, with `BIGSUR_FLOOR: 'false'`.

- [ ] **Step 1: Get the fork details, using the AskUserQuestion tool.** Ask for the fork's URL. Confirm it's public. Get the user's go-ahead to add it as remote `fork`, push `studio/4.1`, and make `studio/4.1` the fork's default branch. Pushing is outward-facing, so don't push without that answer.
- [ ] **Step 2: Push and set the default branch.** `git remote add fork <url> && git push fork studio/4.1`. Then either the user sets the default branch in the fork's Settings, or, with `gh` authenticated, run `gh repo edit <fork> --default-branch studio/4.1`.
- [ ] **Step 3: Start a manual run** (Actions › Studio Release Builds › Run workflow, `skip_deps_cache=true` for a true cold timing), or run `gh workflow run release-builds.yml -R <fork> -f skip_deps_cache=true`. Expected: `prepare` is green within minutes.
- [ ] **Step 4: Watch until the run completes.** Expected: `windows` and both `macos` jobs are green, the artifacts `pkg-windows-x86_64`, `pkg-macos-arm64` and `pkg-macos-x86_64` exist, and the `verify-macos-*` reports show the stage-1 offenses (expected: `minos 15.x` everywhere, plus the Homebrew Python libraries).
- [ ] **Step 5: Record each job's duration in the README's Known limits section.** If any job hit or came near 360 minutes, stop and ask the user via AskUserQuestion. Per the spec, an over-limit build changes the approach. Then run a second manual run with `skip_deps_cache=false` so the default branch's cache gets warm.
- [ ] **Step 6: Fix and commit.** Fix any pipeline-level failures (packaging, paths, action inputs) in `.github/release/*` or the workflow only; upstream changes go through patches. Commit each fix with its reason.

---

### Task 9: Stage 2: Big Sur floor

**Interfaces:** Consumes the Task 6 builder, the Task 3 shim, the Task 4 gate and the Task 2 patches.

- [ ] **Step 1: Delete the stage-1 macOS dependency caches.** `gh cache list -R <fork>`, then `gh cache delete <key>` for each `macos-*-CY2025-*-dependencies` key. Get the user's OK via AskUserQuestion if `gh` isn't authenticated, so they can do it in the web UI (Actions › Caches).
- [ ] **Step 2: Flip the switch and commit.** Set `BIGSUR_FLOOR: 'true'` in `release-builds.yml`, commit, and push to the fork.
- [ ] **Step 3: Run manually and read the reports.** Read both `verify-macos-*` reports, and grep the build logs for `is only available on macOS` and `-Wunguarded-availability`.
- [ ] **Step 4: Fix each offense class.** In order of preference:
  1. `build-bigsur-deps.sh` and the shim, for Homebrew linkage;
  2. a build-time patch, for a dependency that ignores `MACOSX_DEPLOYMENT_TARGET` or code needing macOS 12+;
  3. the `make_python.py` env-override patch, if the shim fails.
  Each fix that changes dependencies requires deleting the caches again (Step 1) before the next run.
- [ ] **Step 5: Repeat Steps 3 and 4 until both macOS jobs pass the enforcing gate.** Expected: the verify step is green, both reports say `0 offenses`, and the dmgs are uploaded.
- [ ] **Step 6: Commit.** Commit each fix with its reason; patches carry their own header comment.

---

### Task 10: Stage 3: first tagged release and hardware acceptance (needs the user)

- [ ] **Step 1: Confirm the tag with the user, using the AskUserQuestion tool,** then push `studio-v4.1.0-1`, or whatever version the tagged `CMakeLists.txt` gives.
- [ ] **Step 2: Watch the run, then check the release.** Expected: `prepare` accepts the tag, all builds are green, and `publish` creates the release with 3 packages, `SHA256SUMS.txt` and the generated notes. If the composite action's `dorny/paths-filter` step errors on the tag push, add a build-time patch to `.github/actions/build-macos/action.yml` (`.github/release/patches/NNNN-paths-filter-base.patch`) that gives the step an explicit `base: ${{ github.sha }}`, delete the tag and the release, and re-tag. This is the spec's designated fix; `skip_deps_cache` doesn't bypass that step.
- [ ] **Step 3: Re-run `publish` from the Actions UI.** Expected: the assets get replaced and the job is green (Review Focus 2).
- [ ] **Step 4: Ask the user, via AskUserQuestion, to run the acceptance checks.**
  - Machines: a Big Sur Intel Mac, an Apple Silicon Mac, and Windows 10/11.
  - Checks: install, first-open bypass, launch, open an EXR sequence and a MOV, play, open the Python console.
  - Collect pass/fail per machine. Any failure goes back to Task 9, Step 4.
