# DeckLink and NDI Video Output Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship upstream's `BlackMagicDevices` (DeckLink) and `NDI` output plugins in all three studio release packages,
and fail the build when one is missing.

**Architecture:** Upstream already builds both plugins when their SDKs are present, so nothing in `cmake/` or `src/`
changes. The release workflow:

- fetches the DeckLink SDK zip from a secret link and passes it to CMake through `release-options.cmake`;
- installs NDI's official SDK before the build (NDI 6 on Windows, pinned NDI 5.6.1 on the Macs);
- checks the installed tree after the build.

A build-time patch keeps both SDKs out of the macOS Actions cache.

**Tech Stack:** GitHub Actions, bash, PowerShell, Python 3.11 + pytest, CMake 3.31 script mode, `git apply` patches.

**Spec:** `docs/superpowers/specs/2026-12-25-video-output-design.md`, which extends
`docs/superpowers/specs/2026-12-10-release-builds-design.md`.

## Global Constraints

- Upstream-owned files (`cmake/`, `src/`, `.github/actions/*`, existing upstream workflows) change only through
  `.github/release/patches/*.patch`.
- The fork is public:
  - no SDK file is ever committed;
  - no SDK link is printed in a log;
  - `secrets.DECKLINK_SDK_URL` and `secrets.PRORES_SDK_URL` are set only on their own fetch steps.
- DeckLink zip file name: `Blackmagic_DeckLink_SDK_<version>.zip`.
  - Version variable `DECKLINK_SDK_VERSION`: default `14.1` (15.0 since 2026-12-26: see the spec's Risks), must match `^[0-9]+\.[0-9]+(\.[0-9]+)?$`.
  - Checksum variable `DECKLINK_SDK_SHA256`: default `2847bb17ccc31209ff46bbb60d491b1e111eebc674999cdbd7d7a763eca251d7` (now the 15.0 zip's `4617f0db…2673`).
- NDI on macOS:
  - URL `https://downloads.ndi.tv/SDK/NDI_SDK_Mac/Install_NDI_SDK_v5_Apple.pkg`
  - SHA-256 `cf252cad19e4e0477f3a7a1ad23282218559d9e9dc6734f18d50b998b9b15ba8`
  - NDI 5.6.1, installs to `/Library/NDI SDK for Apple/`.
- NDI on Windows:
  - URL `https://downloads.ndi.tv/SDK/NDI_SDK/NDI%206%20SDK.exe` (latest 6.x, not pinned, version logged).
  - Inno Setup switches `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP-`.
  - Installs to `C:\Program Files\NDI\NDI 6 SDK`.
- macOS floor: `MACOS_MIN_VERSION` is `11.0`. The staged `libndi.dylib` must not need more, on every build.
- NDI notice text, verbatim: `NDI® is a registered trademark of Vizrt NDI AB.` plus `https://ndi.video/`.
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- The local checkout uses CRLF: keep CRLF in edited files. Patches are generated with `git diff`.
- Test command: `python -m pytest .github/release/tests -q`, using the venv at
  `.superpowers/sdd/2026-12-10-release-builds/venv`. Lint: `actionlint` on the workflow and `shellcheck` on
  `.github/release/*.sh`.

## Review Focus

1. **Warm macOS cache.** The second macOS run after this change restores the dependency cache without the DeckLink
   files. `BlackMagicDevices` must still compile, so no stale ExternalProject stamp may say the SDK is already
   unpacked. Pinned by Task 3's test that the `RV_DEPS_BMD-prefix` stamp folder is also excluded, and by Task 6's
   warm-cache run.
2. **Link leak.** A failed or odd DeckLink download must not print `DECKLINK_SDK_URL`. Pinned by Task 1's
   `test_url_never_printed`.
3. **Dropbox serves a page instead of the zip** (`dl=0`, an expired link, or a rate limit). The build must stop with a
   clear error. Pinned by Task 1's non-zip and checksum tests.
4. **NDI installs somewhere FindNDI_SDK doesn't look.** CMake then quietly skips the plugin. Pinned by Task 2's check
   requiring `NDI` and its runtime library.
5. **Tag build without the DeckLink secret** would publish a release that silently lacks DeckLink. Pinned by
   Task 1's `test_tag_build_without_secret_fails`.

---

### Task 1: DeckLink SDK fetch and CMake wiring

**Files:**
- Create: `.github/release/fetch-decklink-sdk.sh`
- Modify: `.github/release/release-options.cmake` (append a DeckLink block after the ProRes block)
- Test: `.github/release/tests/test_fetch_decklink_sdk.py` (new), `.github/release/tests/test_release_options.py`
  (add 2 tests)

**Interfaces:**
- Produces: `fetch-decklink-sdk.sh <dest-dir>`.
  - Env in: `DECKLINK_SDK_URL`, `DECKLINK_SDK_VERSION`, `DECKLINK_SDK_SHA256`, `GITHUB_ENV`, `GITHUB_REF_TYPE`.
  - Writes `RV_DECKLINK_SDK_ZIP=<path>` to `$GITHUB_ENV`. On Windows the path goes through `cygpath -m`.
  - Exit 0 when skipped or OK, 1 on error.
- Produces: `release-options.cmake` sets `RV_DEPS_BMD_DECKLINK_SDK_ZIP_PATH` to `$ENV{RV_DECKLINK_SDK_ZIP}` (CACHE
  STRING) when that variable is non-empty.

Ruling (plan over the spec's reuse preference): a second script, not a generic one. The ProRes and DeckLink scripts
share only the curl call and the `PK` check, about 10 lines. A generic script would need per-SDK branches for the URL
variable, version rule, file name, checksum and exported variable, which is longer than the duplication.

Ruling (anti-goal "a release that silently lacks DeckLink"): when `GITHUB_REF_TYPE` is `tag` and the secret is empty,
fail. Dispatch runs still skip with a notice, as the spec says.

- [ ] **Step 1: Write the failing tests** in `test_fetch_decklink_sdk.py`.
  - Mirror `test_fetch_prores_sdk.py`: the same `_run`, `_sdk_zip` and `_exported` helpers. `_run` also clears
    `DECKLINK_SDK_SHA256` and `GITHUB_REF_TYPE`, and takes `sha=` and `ref_type=`.
  - Tests that pass a real zip set `sha=` to that zip's actual SHA-256 (`hashlib.sha256`).

```python
def test_no_secret_skips_quietly(tmp_path):            # rc 0, GITHUB_ENV empty, "DECKLINK_SDK_URL" in stdout
def test_tag_build_without_secret_fails(tmp_path):     # ref_type="tag": rc != 0, "::error::" in stdout
def test_downloads_and_exports_path(tmp_path):         # exported name == "Blackmagic_DeckLink_SDK_14.1.zip", bytes equal
def test_version_variable_names_the_zip(tmp_path):     # version="12.9.1" -> "Blackmagic_DeckLink_SDK_12.9.1.zip"
@pytest.mark.parametrize("bad", ["14", "14.1b", "14.1;rm", "../14.1"])
def test_rejects_version_bmd_cmake_cannot_parse(tmp_path, bad):   # rc != 0, "::error::", GITHUB_ENV empty
def test_default_checksum_is_the_pinned_14_1_zip(tmp_path):  # no sha=: rc != 0, "::error::" and "SHA-256" in stdout
def test_checksum_mismatch_fails_and_removes_file(tmp_path): # sha="0"*64: rc != 0, no zip left in dest
def test_rejects_a_download_that_is_not_a_zip(tmp_path):     # html file: rc != 0, "::error::"
def test_failed_download_fails_the_step(tmp_path):           # missing file URL: rc != 0
def test_url_never_printed(tmp_path):                        # for the failing cases above: URL not in stdout+stderr
```

  Add to `test_release_options.py`, using the existing `_cache(tmp_path, **env)` helper:

```python
def test_decklink_stays_off_without_the_zip(tmp_path):
    assert "RV_DEPS_BMD_DECKLINK_SDK_ZIP_PATH" not in _cache(tmp_path)

def test_decklink_path_comes_from_env(tmp_path):
    z = "C:/t/decklink-sdk/Blackmagic_DeckLink_SDK_14.1.zip"
    assert _cache(tmp_path, RV_DECKLINK_SDK_ZIP=z)["RV_DEPS_BMD_DECKLINK_SDK_ZIP_PATH"] == z
```

  If `_cache` only prints a fixed list of names, add `RV_DEPS_BMD_DECKLINK_SDK_ZIP_PATH` to that list.

- [ ] **Step 2: Run the tests and confirm they fail**

  Run: `python -m pytest .github/release/tests/test_fetch_decklink_sdk.py .github/release/tests/test_release_options.py -q`
  Expected: the fetch tests FAIL (the script doesn't exist). The 2 release-options tests FAIL (key missing).

- [ ] **Step 3: Implement `fetch-decklink-sdk.sh`.** Model it on `fetch-prores-sdk.sh`, in this order:
  1. empty URL: on a tag, `::error::` and exit 1; otherwise `::notice::` and exit 0;
  2. check the version against the regex;
  3. `curl -fsSL --retry 5 --retry-delay 5 --retry-all-errors`;
  4. check the `PK` magic bytes;
  5. check SHA-256 with `sha256sum`, or `shasum -a 256` where `sha256sum` is missing. On a mismatch, delete the file,
     print `::error::` naming the expected and actual SHA-256 and how to update `DECKLINK_SDK_SHA256`, and exit 1;
  6. `cygpath -m` when available;
  7. export the path.

  Never echo the URL. Then add the `IF(NOT "$ENV{RV_DECKLINK_SDK_ZIP}" STREQUAL "")` block to
  `release-options.cmake`, with a 2-line comment like the ProRes one.

- [ ] **Step 4: Run the tests and confirm they pass**

  Run the Step 2 command, then `shellcheck .github/release/fetch-decklink-sdk.sh`.
  Expected: all PASS, and shellcheck prints nothing.

- [ ] **Step 5: Commit**

```bash
git add .github/release/fetch-decklink-sdk.sh .github/release/release-options.cmake .github/release/tests/test_fetch_decklink_sdk.py .github/release/tests/test_release_options.py
git commit -m "feat(release): fetch the DeckLink SDK from a secret link, pinned by checksum"
```

### Task 2: Post-build output plugin check

**Files:**
- Create: `.github/release/check_output_plugins.py`
- Test: `.github/release/tests/test_check_output_plugins.py`

**Interfaces:**
- Consumes: from `verify_macos.py` (same folder), `parse_otool_l(text) -> MachOInfo`,
  `check_info(rel, info, max_minos, forbidden) -> list[str]` and `_run(cmd) -> CompletedProcess`.
- Produces:
  - `LAYOUT: dict[str, dict[str, str]]` with:
    - `windows`: `{"plugins": "plugins/Output", "ndi_runtime": "bin/Processing.NDI.Lib.x64.dll"}`
    - `macos`: `{"plugins": "PlugIns/Output", "ndi_runtime": "lib/libndi.dylib"}`
  - `missing_items(root: Path, platform: str, require_decklink: bool) -> list[str]`. A plugin `<Name>` is present
    when `<plugins>/<Name>.dll` exists on Windows, or `<plugins>/<Name>.dylib` or `<Name>.so` on macOS.
  - `ndi_minos_errors(otool_text: str, max_minos: str) -> list[str]`, which is
    `check_info("lib/libndi.dylib", parse_otool_l(otool_text), max_minos, [])`.
  - `main(["--root", dir, "--platform", "windows"|"macos", "--require-decklink", "--max-minos", "11.0"])`.
    `--require-decklink` and `--max-minos` are optional; `--max-minos` applies on macOS only and runs
    `otool -arch all -l` on the NDI runtime. Exit codes: 0 OK, 1 something missing or a minos problem, 2 `--root`
    not found. Errors print as `::error::` lines.

Ruling (spec says "the build stage"): check the installed tree that gets packaged, which is `_install` on Windows and
`_install/RV.app/Contents` on macOS. It is the tree artists receive.

- [ ] **Step 1: Write the failing tests** in `test_check_output_plugins.py`. Build fake trees in `tmp_path`, and
  reuse `tests/fixtures/otool_thin_ok.txt` (minos 11.0) and `otool_fat_mixed.txt` (10.13 and 15.0).

```python
def test_windows_complete_tree_passes(tmp_path):        # NDI.dll, BlackMagicDevices.dll, bin/Processing.NDI.Lib.x64.dll -> []
def test_macos_complete_tree_passes(tmp_path):          # PlugIns/Output/NDI.dylib, BlackMagicDevices.so, lib/libndi.dylib -> []
def test_missing_ndi_plugin_is_reported(tmp_path):      # "NDI" named in the result
def test_missing_ndi_runtime_is_reported(tmp_path):
def test_decklink_only_required_when_asked(tmp_path):   # tree without BlackMagicDevices: [] when False, reported when True
def test_import_library_is_not_a_plugin(tmp_path):      # windows: only NDI.lib present -> NDI reported missing
def test_ndi_minos_ok(fixtures_dir):                    # otool_thin_ok.txt, "11.0" -> []
def test_ndi_minos_too_new(fixtures_dir):               # otool_fat_mixed.txt, "11.0" -> one error mentioning 15.0
def test_cli_missing_root_exits_2(tmp_path):
def test_cli_reports_and_exits_1(tmp_path, capsys):     # "::error::" in stdout
```

- [ ] **Step 2: Run the tests and confirm they fail**

  Run: `python -m pytest .github/release/tests/test_check_output_plugins.py -q`
  Expected: FAIL (module not found).

- [ ] **Step 3: Implement `check_output_plugins.py`** to the interface above. Import from `verify_macos` the way the
  other scripts in that folder import their neighbours (the script runs from the repo root as
  `python .github/release/check_output_plugins.py`). The success line names what it found.

- [ ] **Step 4: Run the tests and confirm they pass.** Run the Step 2 command. Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add .github/release/check_output_plugins.py .github/release/tests/test_check_output_plugins.py
git commit -m "feat(release): fail the build when an output plugin or NDI's runtime is missing"
```

### Task 3: Keep the SDKs out of the macOS Actions cache (patch 0006; numbered 0004 before the rebase onto stage 2)

**Files:**
- Create: `.github/release/patches/0006-macos-deps-cache-excludes-sdks.patch`
- Test: `.github/release/tests/test_build_patches.py` (add 1 test)

**Interfaces:**
- Consumes: the patched tree from `_patched_tree(tmp_path)`, where patches 0001 to 0003 are already applied.
- Produces: in `.github/actions/build-macos/action.yml`, the `path:` of both the restore and the save cache step
  gains these lines, after `./_build/_deps`:

```
          !./_build/RV_DEPS_BMD
          !./_build/RV_DEPS_APPLE
          !./_build/RV_DEPS_DOWNLOAD/RV_DEPS_BMD_*
          !./_build/RV_DEPS_DOWNLOAD/RV_DEPS_APPLE_*
          !./_build/cmake/dependencies/RV_DEPS_BMD-prefix
          !./_build/cmake/dependencies/RV_DEPS_APPLE-prefix
```

  The `-prefix` lines matter. ExternalProject keeps its done-stamps in `<binary dir>/<name>-prefix`, which is under
  the cached `./_build/cmake/dependencies`. A cached stamp with no cached sources would skip unpacking, and the
  plugin would then fail to compile.

- [ ] **Step 1: Write the failing test**

```python
def test_macos_deps_cache_excludes_sdk_files(tmp_path):
    """The fork is public; fork PR workflows can restore its caches. SDKs must not be in them."""
    import yaml
    tree = _patched_tree(tmp_path)
    doc = yaml.safe_load((tree / ".github/actions/build-macos/action.yml").read_text(encoding="utf-8"))
    paths = [s["with"]["path"].split() for s in doc["runs"]["steps"]
             if s.get("uses", "").startswith(("actions/cache/restore@", "actions/cache/save@"))]
    assert len(paths) == 2 and paths[0] == paths[1]
    for p in ("!./_build/RV_DEPS_BMD", "!./_build/RV_DEPS_APPLE", "!./_build/RV_DEPS_DOWNLOAD/RV_DEPS_BMD_*",
              "!./_build/RV_DEPS_DOWNLOAD/RV_DEPS_APPLE_*", "!./_build/cmake/dependencies/RV_DEPS_BMD-prefix",
              "!./_build/cmake/dependencies/RV_DEPS_APPLE-prefix"):
        assert p in paths[0], p
    assert paths[0].index("./_build/RV_DEPS_*") < paths[0].index("!./_build/RV_DEPS_BMD")
```

- [ ] **Step 2: Run it and confirm it fails**

  Run: `python -m pytest .github/release/tests/test_build_patches.py -q`
  Expected: the new test FAILS. Every existing test passes.

- [ ] **Step 3: Generate the patch.**
  1. Apply 0001 to 0003 to a clean copy of the tree.
  2. Edit both `path:` blocks, keeping CRLF.
  3. Run `git diff` on the action file.
  4. Prepend a "Why:" header in the style of 0002: the fork is public, why the `-prefix` stamps go too, and
     "Keep while the fork is public."
  5. Check that all four patches apply in order: `git apply --check` on each, in sequence, on a clean tree.

- [ ] **Step 4: Run the tests and confirm they pass**

  Run: `python -m pytest .github/release/tests -q`
  Expected: all PASS. Patch-order tests such as "patches apply cleanly" still pass.

- [ ] **Step 5: Commit**

```bash
git add .github/release/patches/0006-macos-deps-cache-excludes-sdks.patch .github/release/tests/test_build_patches.py
git commit -m "fix(release): keep the DeckLink and ProRes SDKs out of the public macOS cache"
```

### Task 4: Workflow steps

**Files:**
- Modify: `.github/workflows/release-builds.yml` (windows and macos jobs)
- Test: `.github/release/tests/test_workflow.py`

**Interfaces:**
- Consumes: `fetch-decklink-sdk.sh <dest-dir>` (Task 1) and `check_output_plugins.py` (Task 2).
- Produces these steps.
  - Windows, after "Fetch Apple ProRes SDK" and before "Build OpenRV":
    1. "Fetch Blackmagic DeckLink SDK". `shell: bash`. Step env:
       - `DECKLINK_SDK_URL: ${{ secrets.DECKLINK_SDK_URL }}`
       - `DECKLINK_SDK_VERSION: ${{ vars.DECKLINK_SDK_VERSION }}`
       - `DECKLINK_SDK_SHA256: ${{ vars.DECKLINK_SDK_SHA256 }}`

       Run: `bash .github/release/fetch-decklink-sdk.sh "$RUNNER_TEMP/decklink-sdk"`.
    2. "Install NDI SDK". `shell: pwsh`:
       - `Invoke-WebRequest` the Windows URL to `$env:RUNNER_TEMP\ndi-sdk.exe`.
       - `Start-Process -Wait -PassThru` with the four Inno switches. Fail on a non-zero exit code.
       - Fail with `::error::` unless `C:\Program Files\NDI\NDI 6 SDK\Bin\x64\Processing.NDI.Lib.x64.dll` exists.
       - Print `NDI SDK <ProductVersion>` from that DLL's `VersionInfo`.
  - Windows, after "Check FFmpeg codecs": "Check output plugins". `shell: bash`. Run:
    `python .github/release/check_output_plugins.py --root _install --platform windows ${RV_DECKLINK_SDK_ZIP:+--require-decklink}`.
  - macOS, after "Apply build-time patches" and before "Build OpenRV": the same DeckLink fetch step (bash), then
    "Install NDI SDK":
    - `curl -fsSL --retry 5 -o "$RUNNER_TEMP/ndi-sdk.pkg"` the Mac URL;
    - `echo "<sha>  $RUNNER_TEMP/ndi-sdk.pkg" | shasum -a 256 -c -`;
    - `sudo installer -pkg "$RUNNER_TEMP/ndi-sdk.pkg" -target /`;
    - `pkgutil --pkg-info com.newtek.NDI.SDK` to log the version.

    The URL and the SHA-256 sit in job-level env `NDI_SDK_MAC_URL` and `NDI_SDK_MAC_SHA256`, so tests can read them.
  - macOS, after "Check FFmpeg codecs": "Check output plugins" with `if: steps.build.outcome == 'success'`. Run:
    `python3 .github/release/check_output_plugins.py --root _install/RV.app/Contents --platform macos --max-minos "$MACOS_MIN_VERSION" ${RV_DECKLINK_SDK_ZIP:+--require-decklink}`.

Ruling: the DeckLink fetch goes into both macOS matrix jobs, not only Windows. The spec ships the plugin in all
three packages.

- [ ] **Step 1: Write the failing tests** in `test_workflow.py`:

```python
def test_decklink_secret_only_reaches_its_fetch_steps():
    # windows and macos: fetch step env as above; order apply_patches < fetch < build
    raw = (ROOT / ".github/workflows/release-builds.yml").read_text(encoding="utf-8")
    assert raw.count("secrets.DECKLINK_SDK_URL") == 2 and raw.count("secrets.") == 3

def test_ndi_sdk_installed_before_build():
    # windows: Install NDI SDK step uses the "NDI%206%20SDK.exe" URL and all four Inno switches, before the build
    # macos: job env NDI_SDK_MAC_URL ends with "Install_NDI_SDK_v5_Apple.pkg",
    #        NDI_SDK_MAC_SHA256 == "cf252cad19e4e0477f3a7a1ad23282218559d9e9dc6734f18d50b998b9b15ba8",
    #        the step runs "shasum -a 256 -c" before "installer -pkg", and sits before the build

def test_build_jobs_check_output_plugins_after_build():
    # both jobs: check step after the build step and after check_ffmpeg_codecs; "--require-decklink" behind
    # ${RV_DECKLINK_SDK_ZIP:+...}; macos: if == "steps.build.outcome == 'success'", "--max-minos" present,
    # root "_install/RV.app/Contents"; windows root "_install"
```

  Update `test_prores_sdk_secret_only_reaches_the_fetch_step`: change its last assert to
  `raw.count("secrets.PRORES_SDK_URL") == 1`. The total count moves to the new test.

- [ ] **Step 2: Run the tests and confirm they fail**

  Run: `python -m pytest .github/release/tests/test_workflow.py -q`
  Expected: the 3 new tests FAIL. The updated ProRes test passes.

- [ ] **Step 3: Add the steps** listed above. Comment each new step in one line, as the existing steps are commented.

- [ ] **Step 4: Run the tests and lint, and confirm they pass**

  Run: `python -m pytest .github/release/tests -q` and `actionlint .github/workflows/release-builds.yml`.
  Expected: all PASS, and actionlint prints nothing.

- [ ] **Step 5: Commit**

```bash
git add .github/workflows/release-builds.yml .github/release/tests/test_workflow.py
git commit -m "feat(release): build the DeckLink and NDI output plugins on all three platforms"
```

### Task 5: Release notes and operator guide

**Files:**
- Modify: `.github/release/release_meta.py` (`render_notes`)
- Modify: `.github/release/README.md`
- Test: `.github/release/tests/test_release_meta.py` (add 1 test)

**Interfaces:**
- Produces: `render_notes(...)` output gains a `## Video output` section after `## Installing`. The signature doesn't
  change.

- [ ] **Step 1: Write the failing test**

```python
def test_notes_cover_video_output_and_ndi_notice():
    n = render_notes("v4.1.0-1", "4.1.0", "b", "s", [], macos_min="11.0")
    assert "## Video output" in n
    assert "Blackmagic Desktop Video" in n
    assert "NDI® is a registered trademark of Vizrt NDI AB." in n and "https://ndi.video/" in n
```

- [ ] **Step 2: Run it and confirm it fails**

  Run: `python -m pytest .github/release/tests/test_release_meta.py -q`
  Expected: the new test FAILS.

- [ ] **Step 3: Write the copy.**
  - Notes section, 4 lines:
    - DeckLink output needs Blackmagic Desktop Video installed on that machine;
    - NDI output needs nothing extra;
    - Macs use NDI 5.6.1 so they keep running on Big Sur;
    - the notice line and link.
  - README, a new `## Video output` section after `## Codecs`:
    - what each platform gets;
    - the `DECKLINK_SDK_URL` secret (a Dropbox link with `dl=1`);
    - how to update the DeckLink SDK: upload the new zip, update the secret, set `DECKLINK_SDK_VERSION` and
      `DECKLINK_SDK_SHA256`;
    - why the Macs use NDI 5.6.1 (NDI 6.4 needs macOS 13);
    - that a tag build fails without the secret;
    - the NDI notice.
  - README, `## Known limits`:
    - DeckLink isn't supported on Big Sur Macs (the user decided no Big Sur Mac drives a card);
    - Windows NDI follows NDI's "latest" link.

- [ ] **Step 4: Run the tests and confirm they pass**

  Run: `python -m pytest .github/release/tests -q`
  Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add .github/release/release_meta.py .github/release/README.md .github/release/tests/test_release_meta.py
git commit -m "docs(release): video output notes and the NDI notice"
```

### Task 6: Prove it in CI

**Files:** only those a CI fix needs. Each fix gets a failing test first, under superpowers:systematic-debugging.

- [ ] **Step 1: Hand over the push.** Push from this machine hangs, so the user pushes `studio/4.1`.
  - The user adds the repository secret `DECKLINK_SDK_URL`: their Dropbox link with `dl=0` changed to `dl=1`.
  - The user starts "Studio Release Builds" with "Run workflow".
  - Ask them through AskUserQuestion.
- [ ] **Step 2: Watch the run.** Poll the jobs API every 10 minutes (unauthenticated limit: 60 requests an hour), and
  stop early on a failure. Expected: all of the following succeed:
  - Prepare;
  - on Windows: "Fetch Blackmagic DeckLink SDK", "Install NDI SDK", "Build OpenRV", "Check FFmpeg codecs" and
    "Check output plugins";
  - the same steps on both macOS jobs.
- [ ] **Step 3: On a failure,** read the step's annotations through `check-runs/<job_id>/annotations`. The likely
  spots, each with a build-time patch as its fix:
  - `midl.exe` not on PATH on Windows;
  - FindNDI_SDK not seeing `PROGRAMFILES` under MSYS2;
  - `@rpath/libndi.dylib` not resolving from `PlugIns/Output`.
- [ ] **Step 4: Warm-cache run.** After a green cold run, start a second run (Review Focus 1). Expected: the macOS
  jobs restore the dependency cache, and "Check output plugins" passes with `BlackMagicDevices`.
- [ ] **Step 5: Record the results.** Note the run IDs, the NDI versions from the logs, and the durations in the
  ledger. Tell the user which artifacts to download, and what to test on hardware:
  - DeckLink output in the review room;
  - NDI from each platform;
  - that the Intel package opens on Big Sur.
