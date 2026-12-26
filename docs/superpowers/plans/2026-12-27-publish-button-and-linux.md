# Publish Button and Rocky 9 Linux Package Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A "Publish release" checkbox on the release workflow that tags and publishes only after every build passes,
and a fourth package built on Rocky Linux 9 that is proven to start on a bare Rocky 9.0 machine.

**Architecture:** `prepare` decides version, tag and whether to publish (`release_meta.py`). `publish` creates the tag
through the release API only at the end. Linux is two new jobs in `release-builds.yml`:

- `linux` builds in upstream's `rockylinux:9` container through the upstream `build-linux` action, with Linux-only
  patches kept outside `patches/` so the macOS cache keys don't change;
- `linux-smoke` unpacks the tarball on Rocky 9.0 with BaseOS and AppStream only, and fails on any missing library.

**Tech Stack:** GitHub Actions, bash, Python 3 (3.9 in Rocky containers, 3.11 in `prepare`) + pytest, `git apply` patches.

**Spec:** `docs/superpowers/specs/2026-12-27-publish-button-and-linux-design.md`, which extends
`docs/superpowers/specs/2026-12-10-release-builds-design.md` and `docs/superpowers/specs/2026-12-25-video-output-design.md`.

## Global Constraints

- Upstream-owned files (`cmake/`, `src/`, `.github/actions/*`, existing upstream workflows) change only through patches:
  shared ones in `.github/release/patches/`, Linux-only ones in `.github/release/patches-linux/`.
- Never add or change a file in `.github/release/patches/` or `.github/release/release-options.cmake` in this plan:
  the macOS dependency cache key hashes both, and a change costs a cold Mac build (Intel ≈ 4 h 15 min).
- The fork is public: no SDK file is committed, no SDK link is printed, and `secrets.DECKLINK_SDK_URL` is set only on
  the DeckLink fetch steps.
- Tag format: `studio-v<X.Y.Z>-<n>`; version `v<X.Y.Z>-<n>`; dev version `<X.Y.Z>-dev-<sha7>`.
- Publish from the button only on the repository's default branch (`github.event.repository.default_branch`).
- Linux build values, the same as upstream's Rocky 9 CY2025 Release job: image `amd64/rockylinux:9`,
  `rocky-version: "9"`, `build-type: Release`, `qt-version: 6.5.3`, `cmake-version: 3.31.6`,
  `python-version: 3.11.8`, `vfx-platform: CY2025`, `extra_repo: crb`.
- Linux package name: `OpenRV-<version>-linux-rocky9-x86_64.tar.gz`, one top folder `OpenRV-<version>/`.
  Artifact name: `pkg-linux-x86_64`.
- Linux layout: plugins in `plugins/Output` (lowercase), NDI runtime `lib/libndi.so*`. `bin/rv` is a tcsh wrapper that
  sets `LD_LIBRARY_PATH=$RV_HOME/lib` (and adds `lib/OpenSSL` in some cases) before running `bin/rv.bin`.
- Never bundle the graphics driver, display or C runtime libraries: `libc`, `libm`, `libdl`, `libpthread`, `librt`,
  `ld-linux`, `libGL`, `libGLX`, `libGLdispatch`, `libEGL`, `libX11`, `libxcb`, `libdrm`, `libgbm`.
- Run gate image: `rockylinux/rockylinux:9.0`, with repos pinned to `https://dl.rockylinux.org/vault/rocky/9.0/` and
  EPEL and CRB off.
- NDI Linux SDK: `https://downloads.ndi.tv/SDK/NDI_SDK_Linux/Install_NDI_SDK_v6_Linux.tar.gz` (latest 6.x, not
  pinned, version logged).
- Never tick "Publish release" in a test run: it creates a public tag and release. The studio does the first one.
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Files under `.github/release/` are LF.
- Test command: `python -m pytest .github/release/tests -q`, using the venv at
  `.superpowers/sdd/2026-12-10-release-builds/venv`. Lint: `actionlint .github/workflows/release-builds.yml` and
  `shellcheck .github/release/*.sh`.

## Review Focus

1. **Button ticked on a branch other than the default branch.** The run must stop in `prepare` and publish nothing.
   Pinned by Task 1's `test_publish_refused_off_default_branch`.
2. **Odd tag sets:** gaps, other upstream versions, malformed `studio-*` names. The next number must be one more than
   the highest valid one for this upstream version. Pinned by Task 1's `next_build_number` tests.
3. **The tag already exists on another commit**, for example pushed by hand during the 4-hour build. `publish` must fail
   before the release step. Pinned by Task 2's `test_publish_guards_existing_tag_before_release`.
4. **Publishing without `DECKLINK_SDK_URL`.** A button run with Publish ticked must fail like a tag build. Pinned by
   Task 2's `test_release_build_without_secret_fails`.
5. **Package loses symlinks or exec bits, or bundles a driver library.** Either breaks RV on artists' machines. Pinned
   by Task 5's `test_tarball_keeps_symlinks_and_modes` and `test_bundle_refuses_driver_libs`.

---

### Task 1: Release plan in `release_meta.py`

**Files:**
- Modify: `.github/release/release_meta.py`
- Test: `.github/release/tests/test_release_meta.py`

**Interfaces:**
- Produces:
  - `next_build_number(tags: Iterable[str], upstream: str) -> int`
  - `release_plan(event: str, ref_type: str, ref_name: str, sha: str, upstream: str, publish: bool, default_branch: str, tags: Iterable[str]) -> dict[str, str]`
    returns keys `version`, `tag`, `publish` (`"true"`/`"false"`); raises `ValueError` with the operator message.
  - CLI `release_meta.py version` gains `--event-name`, `--publish {true,false}` (default `false`),
    `--default-branch`, and `--tags-file` (one tag name per line; optional, missing means none). It writes `version`,
    `tag`, `publish` and `upstream_version` to `GITHUB_OUTPUT`.

- [ ] **Step 1: Write the failing tests**

```python
def test_next_build_number_empty():
    assert next_build_number([], "4.1.0") == 1

def test_next_build_number_takes_highest_for_this_version():
    tags = ["studio-v4.1.0-1", "studio-v4.1.0-3", "studio-v4.0.2-9", "studio-4.1.0-7", "studio-v4.1.0-x", "v4.1.0"]
    assert next_build_number(tags, "4.1.0") == 4

def test_publish_from_default_branch_plans_next_tag():
    p = release_plan("workflow_dispatch", "branch", "studio/4.1", "abcdef1234", "4.1.0", True, "studio/4.1",
                     ["studio-v4.1.0-1"])
    assert p == {"version": "v4.1.0-2", "tag": "studio-v4.1.0-2", "publish": "true"}

def test_publish_refused_off_default_branch():
    with pytest.raises(ValueError, match="default branch 'studio/4.1'"):
        release_plan("workflow_dispatch", "branch", "feature/x", "abcdef1234", "4.1.0", True, "studio/4.1", [])

def test_publish_refused_on_tag_ref_dispatch():
    with pytest.raises(ValueError):
        release_plan("workflow_dispatch", "tag", "studio-v4.1.0-1", "abcdef1234", "4.1.0", True, "studio/4.1", [])

def test_unticked_dispatch_publishes_nothing():
    p = release_plan("workflow_dispatch", "branch", "studio/4.1", "abcdef1234", "4.1.0", False, "studio/4.1", [])
    assert p == {"version": "4.1.0-dev-abcdef1", "tag": "", "publish": "false"}

def test_unticked_dispatch_on_tag_ref_builds_tag_version_without_publishing():
    p = release_plan("workflow_dispatch", "tag", "studio-v4.1.0-1", "abcdef1234", "4.1.0", False, "studio/4.1", [])
    assert p == {"version": "v4.1.0-1", "tag": "", "publish": "false"}

def test_tag_push_publishes_that_tag():
    p = release_plan("push", "tag", "studio-v4.1.0-2", "abcdef1234", "4.1.0", False, "studio/4.1", [])
    assert p == {"version": "v4.1.0-2", "tag": "studio-v4.1.0-2", "publish": "true"}
```

Plus `test_cli_version_publish_writes_tag_and_publish(tmp_path, monkeypatch)`, modelled on
`test_cli_version_writes_github_output`: a `--tags-file` holding `studio-v4.1.0-1`, `--publish true`,
`--event-name workflow_dispatch`, `--ref-type branch`, `--ref-name studio/4.1`, `--default-branch studio/4.1`. Assert
`GITHUB_OUTPUT` contains `tag=studio-v4.1.0-2`, `publish=true` and `version=v4.1.0-2`. Update the existing CLI tests,
which pass no new flags, to also assert `publish=false`.

- [ ] **Step 2: Run them to verify they fail**

Run: `python -m pytest .github/release/tests/test_release_meta.py -q`
Expected: FAIL, `ImportError: cannot import name 'next_build_number'`.

- [ ] **Step 3: Implement `next_build_number`, `release_plan` and the CLI flags**

Reuse `TAG_RE` and `compute_version`. Rules:

- `event == "push"`: the tag is published.
- A ticked box needs `ref_type == "branch"` and `ref_name == default_branch`. The error reads
  `Publish release only works on the default branch '<default>'; this run is on '<ref_name>'`.
- Anything else falls back to `compute_version`.

A bad tag-push tag still raises the existing errors, and the CLI still exits 1 on `ValueError`.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest .github/release/tests/test_release_meta.py -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add .github/release/release_meta.py .github/release/tests/test_release_meta.py
git commit -m "feat(release): plan version, tag and publish for the publish button"
```

### Task 2: Publish button in the workflow

**Files:**
- Modify: `.github/workflows/release-builds.yml` (`on.workflow_dispatch.inputs`, `prepare`, the DeckLink fetch steps,
  `publish`)
- Modify: `.github/release/fetch-decklink-sdk.sh` (the release rule keys on `RELEASE_BUILD=true`, not `GITHUB_REF_TYPE`)
- Modify: `.github/release/README.md` ("Cutting a release")
- Test: `.github/release/tests/test_workflow.py`, `.github/release/tests/test_fetch_decklink_sdk.py`

**Interfaces:**
- Consumes: Task 1's CLI flags and outputs.
- Produces:
  - `prepare` outputs: `version`, `upstream_version`, `tag`, `publish`.
  - The DeckLink fetch steps get env `RELEASE_BUILD: ${{ needs.prepare.outputs.publish }}`; Task 6 reuses this on Linux.

- [ ] **Step 1: Write the failing tests**

In `test_workflow.py`, replace `test_publish_overwrites_and_is_tag_only` and `test_publish_only_on_tag_push_not_dispatch`
with:

```python
def test_publish_input_is_an_unticked_boolean():
    i = ON["workflow_dispatch"]["inputs"]["publish"]
    assert i["type"] == "boolean" and i["default"] is False

def test_prepare_plans_release_from_button_and_tags():
    run = next(s for s in _steps("prepare") if s.get("id") == "meta")["run"]
    for flag in ('--event-name "$GITHUB_EVENT_NAME"', "--publish", "--default-branch", "--tags-file"):
        assert flag in run
    assert "inputs.publish" in str(_steps("prepare"))
    assert "default_branch" in str(_steps("prepare"))
    outs = WF["jobs"]["prepare"]["outputs"]
    assert outs["tag"] == "${{ steps.meta.outputs.tag }}" and outs["publish"] == "${{ steps.meta.outputs.publish }}"

def test_publish_runs_on_plan_and_tags_built_commit():
    p = WF["jobs"]["publish"]
    assert p["if"] == "needs.prepare.outputs.publish == 'true'"
    assert p["permissions"] == {"contents": "write"}
    rel = next(s for s in p["steps"] if s.get("uses", "").startswith("softprops/action-gh-release@"))
    assert rel["with"]["tag_name"] == "${{ needs.prepare.outputs.tag }}"
    assert rel["with"]["target_commitish"] == "${{ github.sha }}"
    assert rel["with"]["overwrite_files"] is True

def test_publish_guards_existing_tag_before_release():
    steps = WF["jobs"]["publish"]["steps"]
    guard = next(i for i, s in enumerate(steps) if "GITHUB_SHA" in s.get("run", "") and "TAG" in s.get("run", ""))
    rel = next(i for i, s in enumerate(steps) if s.get("uses", "").startswith("softprops/action-gh-release@"))
    assert guard < rel

def test_decklink_fetch_knows_release_builds():
    for job in ("windows", "macos"):
        s = next(s for s in _steps(job) if "fetch-decklink-sdk.sh" in s.get("run", ""))
        assert s["env"]["RELEASE_BUILD"] == "${{ needs.prepare.outputs.publish }}"
```

Plus a test that the guard step runs against a scratch git repo: the guard passes when the tag is absent or points at
`GITHUB_SHA`, and exits non-zero when it points at another commit. Extract its `run` the way `_configure_args` does in
`test_build_patches.py`, and use a local bare repo as `origin`.

In `test_fetch_decklink_sdk.py`, rename `test_tag_build_without_secret_fails` to `test_release_build_without_secret_fails`,
driven by `RELEASE_BUILD=true` in place of `GITHUB_REF_TYPE=tag`. Add `test_tag_ref_alone_is_not_a_release_build`: with
`GITHUB_REF_TYPE=tag`, no `RELEASE_BUILD` and no secret, the script exits 0 with the notice. Update `OWN_ENV` to match.

- [ ] **Step 2: Run them to verify they fail**

Run: `python -m pytest .github/release/tests/test_workflow.py .github/release/tests/test_fetch_decklink_sdk.py -q`
Expected: the new tests FAIL with `KeyError: 'publish'`, the assertion messages, and an exit code of 0 where 1 is
expected.

- [ ] **Step 3: Implement**

- **Input:** `publish`, `type: boolean`, `default: false`, description `Publish a GitHub release (default branch only)`.
- **`prepare`:** before `meta`, write `git ls-remote --tags --refs origin 'refs/tags/studio-v*'` names (strip
  `refs/tags/`) to a file. Pass `--event-name "$GITHUB_EVENT_NAME"`, `--publish "${{ inputs.publish || false }}"` and
  `--default-branch "${{ github.event.repository.default_branch }}"`. Pass the expressions through `env:`, not inline
  in `run`. Add the `tag` and `publish` outputs.
- **`publish`:**
  - Set `if` as tested.
  - Add a guard step before the release:
    - fetch `refs/tags/$TAG` from `origin` if it exists;
    - fail with `::error::Tag $TAG already exists on another commit` unless `git rev-parse "$TAG^{commit}"` equals
      `$GITHUB_SHA`.
  - Release step: `tag_name: ${{ needs.prepare.outputs.tag }}` and `target_commitish: ${{ github.sha }}`.
- **`fetch-decklink-sdk.sh`:** the header comment documents `RELEASE_BUILD` and drops `GITHUB_REF_TYPE`.
- **README:**
  - "Cutting a release": Run workflow on the default branch, tick **Publish release**, and the run tags
    `studio-v<X.Y.Z>-<n>` and publishes when everything passes.
  - Tag push stays as the alternative.
  - A failed run uses no number.

- [ ] **Step 4: Run tests and lint to verify they pass**

Run: `python -m pytest .github/release/tests -q && actionlint .github/workflows/release-builds.yml && shellcheck .github/release/*.sh`
Expected: all pass, no lint output.

- [ ] **Step 5: Commit**

```bash
git add .github/workflows/release-builds.yml .github/release/fetch-decklink-sdk.sh .github/release/README.md .github/release/tests/
git commit -m "feat(release): publish from a Run workflow checkbox on the default branch"
```

### Task 3: Linux-only build patch

**Files:**
- Create: `.github/release/patches-linux/0001-build-linux-release-options.patch`
- Modify: `.github/release/tests/test_build_patches.py`
- Modify: `.github/release/README.md` (patch section: what `patches-linux/` is and why it is separate)

**Interfaces:**
- Produces:
  - `LINUX_PATCH_DIR` in the tests.
  - Patched `build-linux` behaviour:
    - its "Configure OpenRV" step appends `-C "$RV_CMAKE_INITIAL_CACHE"` when the variable is set;
    - its "Free some spaces for the install steps" step leaves `_build/RV_DEPS_FFMPEG/src/config_components.h` in place.

- [ ] **Step 1: Write the failing tests**

Give `_patched_tree(tmp_path, patch_dirs=(PATCH_DIR,))` a `patch_dirs` parameter, applied in order. Then:

```python
def test_linux_patches_apply_after_shared_patches(tmp_path):
    _patched_tree(tmp_path, (PATCH_DIR, LINUX_PATCH_DIR))

def test_linux_configure_uses_release_initial_cache_when_set(tmp_path):
    tree = _patched_tree(tmp_path, (PATCH_DIR, LINUX_PATCH_DIR))
    args = _configure_args(tree, "build-linux", tmp_path, RV_CMAKE_INITIAL_CACHE="/w/release options.cmake")
    assert args[args.index("-C") + 1] == "/w/release options.cmake"
    assert "-C" not in _configure_args(tree, "build-linux", tmp_path)

def test_linux_cleanup_keeps_ffmpeg_config_header(tmp_path):
    # Runs the patched cleanup step in a scratch dir holding _build/RV_DEPS_FFMPEG/src/config_components.h,
    # _build/RV_DEPS_OIIO/x and _build/_deps/y. After: the header exists with its content; RV_DEPS_OIIO and _deps are gone.
    ...

def test_macos_cache_key_does_not_cover_linux_patches():
    assert LINUX_PATCH_DIR.parent == PATCH_DIR.parent and LINUX_PATCH_DIR.name != PATCH_DIR.name
    assert list(LINUX_PATCH_DIR.glob("*.patch")) and not list(PATCH_DIR.glob("*linux*"))
```

The file-copy loop in `_patched_tree` must read the `+++ b/` paths from every directory's patches.

- [ ] **Step 2: Run them to verify they fail**

Run: `python -m pytest .github/release/tests/test_build_patches.py -q`
Expected: FAIL, because `patches-linux` doesn't exist and `-C` is not in the `build-linux` arguments.

- [ ] **Step 3: Write the patch**

Edit a scratch copy of `.github/actions/build-linux/action.yml`, `git diff` it into the patch, and restore the file.
Start the patch with a "Why:" comment in the style of 0002: the reason, what keeps it, and "Linux-only, kept out of
`patches/` so the macOS cache key doesn't change".

- **Configure:** add `${RV_CMAKE_INITIAL_CACHE:+-C "$RV_CMAKE_INITIAL_CACHE"}`.
- **Cleanup:**
  - before the `rm`, copy the header to `${RUNNER_TEMP:-/tmp}`;
  - after the `rm`, restore it to `_build/RV_DEPS_FFMPEG/src/`;
  - do both only if the header existed.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest .github/release/tests -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add .github/release/patches-linux .github/release/tests/test_build_patches.py .github/release/README.md
git commit -m "feat(release): Linux-only patch for release options and the codec check"
```

### Task 4: Linux output-plugin check and NDI SDK install

**Files:**
- Modify: `.github/release/check_output_plugins.py`
- Create: `.github/release/install-ndi-sdk-linux.sh`
- Test: `.github/release/tests/test_check_output_plugins.py`, `.github/release/tests/test_install_ndi_sdk_linux.py`

**Interfaces:**
- Produces:
  - `check_output_plugins.py --platform linux --root _install [--require-decklink]`.
  - `install-ndi-sdk-linux.sh <dest-dir>`: downloads the SDK, installs it non-interactively under `<dest-dir>`, appends
    `NDI_SDK_ROOT=<sdk dir holding include/ and lib/x86_64-linux-gnu/>` to `GITHUB_ENV`, and prints
    `NDI SDK for Linux <version>`, the version read from the `libndi.so.<x.y.z>` file name.

- [ ] **Step 1: Write the failing tests**

- `test_linux_complete_tree_passes`: `plugins/Output/NDI.so`, `plugins/Output/BlackMagicDevices.so` and
  `lib/libndi.so.6` exist. Expect no missing items with `require_decklink=True`.
- `test_linux_missing_ndi_runtime_is_reported`: same tree without `lib/libndi.so*`. Expect the NDI runtime item.
- `test_linux_plugins_dir_is_lowercase`: the plugins are only in `PlugIns/Output`. Expect both plugins reported
  missing.
- `test_install_ndi_sdk_linux.py`: a fake `curl` on PATH serves a tarball that holds a fake
  `Install_NDI_SDK_v6_Linux.sh`, modelled on `test_fetch_decklink_sdk.py`. The fake script refuses to unpack unless
  it reads `y` on stdin, then creates `NDI SDK for Linux/include/Processing.NDI.Lib.h` and
  `lib/x86_64-linux-gnu/libndi.so.6.2.1`. The tests check:
  - `NDI_SDK_ROOT` in `GITHUB_ENV`;
  - `6.2.1` in stdout;
  - exit 1 when curl fails;
  - exit 1 when no `libndi.so.*` results.

- [ ] **Step 2: Run them to verify they fail**

Run: `python -m pytest .github/release/tests/test_check_output_plugins.py .github/release/tests/test_install_ndi_sdk_linux.py -q`
Expected: FAIL, with `KeyError: 'linux'` and a missing script.

- [ ] **Step 3: Implement**

- **`check_output_plugins.py`:**
  - `LAYOUT["linux"] = {"plugins": "plugins/Output", "ndi_runtime": "lib/libndi.so*"}` and
    `PLUGIN_SUFFIXES["linux"] = (".so",)`;
  - the runtime check uses `any(root.glob(pattern))`, which still matches exact paths on the other platforms;
  - update the docstring usage.
- **`install-ndi-sdk-linux.sh`:**
  - `set -euo pipefail`;
  - `curl -fsSL --retry 5`;
  - `tar -xzf`;
  - run the installer with `yes y | PAGER=cat` and check where it unpacked on the first CI run;
  - fail with `::error::` if the SDK dir or `libndi.so.*` is missing.

- [ ] **Step 4: Run tests and shellcheck to verify they pass**

Run: `python -m pytest .github/release/tests -q && shellcheck .github/release/*.sh`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add .github/release/check_output_plugins.py .github/release/install-ndi-sdk-linux.sh .github/release/tests/
git commit -m "feat(release): Linux output-plugin check and NDI SDK install"
```

### Task 5: Linux packaging, bundled libraries, run gate and notes

**Files:**
- Create: `.github/release/package_linux.py`, `.github/release/smoke_linux.py`
- Create: `.github/release/linux-bundled-libs.txt` (one soname per line, `#` comments; starts empty but for a comment)
- Create: `.github/release/linux-runtime-packages.txt` (one Rocky 9 BaseOS/AppStream package per line, `#` comments)
- Modify: `.github/release/release_meta.py` (`render_notes` gains `linux_packages: list[str]`; the `notes` CLI gains
  `--linux-packages-file`)
- Modify: `.github/release/README.md` (package table row, Linux section)
- Test: `.github/release/tests/test_package_linux.py`, `.github/release/tests/test_smoke_linux.py`,
  `.github/release/tests/test_release_meta.py`

**Interfaces:**
- Produces:
  - `read_list(path: Path) -> list[str]`, in `package_linux.py`, which skips blanks and `#` lines;
    `smoke_linux.py` imports it.
  - `bundle_libs(install_dir: Path, sonames: list[str], search_dirs: list[Path]) -> list[str]`: copies each soname's
    resolved file into `install_dir/lib/<soname>`. It raises `ValueError` for a name in the never-bundle list (Global
    Constraints), and for a soname found in no search dir.
  - `make_tarball(install_dir: Path, version: str, out_dir: Path) -> Path`.
  - CLI: `package_linux.py --install-dir _install --version V --out dist --bundle-list FILE [--search-dir /usr/lib64]`.
  - `ldd_missing(ldd_output: str) -> list[str]`, in `smoke_linux.py`.
  - CLI: `smoke_linux.py --tarball T --work DIR`. It exits 1 when either check fails, listing every missing soname.
    The two checks:
    - `ldd` on every ELF file, with `LD_LIBRARY_PATH=<pkg>/lib:<pkg>/lib/OpenSSL`;
    - `bin/rv -version` under `QT_QPA_PLATFORM=offscreen` with a 120 s timeout.

- [ ] **Step 1: Write the failing tests**

```python
def test_tarball_keeps_symlinks_and_modes(tmp_path):
    # _install/bin/rv.bin mode 0o755, _install/lib/libx.so.1.2 + symlink libx.so.1 -> libx.so.1.2
    # make_tarball(...) -> name OpenRV-v4.1.0-1-linux-rocky9-x86_64.tar.gz; members under OpenRV-v4.1.0-1/;
    # bin/rv.bin keeps 0o755; lib/libx.so.1 is a symlink (issym()) to libx.so.1.2

def test_bundle_copies_resolved_file_under_soname(tmp_path):
    # search dir: libOSMesa.so.8 -> libOSMesa.so.8.0.0 (real file "data")
    # bundle_libs(inst, ["libOSMesa.so.8"], [search]) == ["libOSMesa.so.8"]; inst/lib/libOSMesa.so.8 is a regular file with "data"

def test_bundle_refuses_driver_libs(tmp_path):
    with pytest.raises(ValueError, match="libGL.so.1"):
        bundle_libs(tmp_path, ["libGL.so.1"], [tmp_path])

def test_bundle_missing_soname_fails(tmp_path): ...

def test_read_list_skips_comments_and_blanks(tmp_path): ...

def test_ldd_missing_parses_not_found():
    out = "\tlibfoo.so.1 => not found\n\tlibc.so.6 => /lib64/libc.so.6 (0x7f)\n\tlibbar.so => not found\n"
    assert ldd_missing(out) == ["libfoo.so.1", "libbar.so"]

def test_notes_cover_linux():
    n = render_notes(..., linux_packages=["tcsh", "mesa-libGL"])  # other args as in test_notes_contents
    assert "linux-rocky9-x86_64.tar.gz" in n and "bin/rv" in n and "Rocky, Alma or RHEL 9" in n
    assert "dnf install tcsh mesa-libGL" in n
```

Also add a CLI test for `package_linux.py` that bundles from a `--search-dir` fixture, and a CLI test for
`smoke_linux.py` on a tarball holding no ELF files and a stub `bin/rv` that echoes a version. Expect exit 0.

Some tests need real symlinks, exec bits, or a directly executed `bin/rv`. Mark them
`pytest.mark.skipif(os.name == "nt", ...)`: Windows can't create symlinks without privileges. `prepare` runs them on
`ubuntu-latest`, so CI still covers them.

- [ ] **Step 2: Run them to verify they fail**

Run: `python -m pytest .github/release/tests/test_package_linux.py .github/release/tests/test_smoke_linux.py .github/release/tests/test_release_meta.py -q`
Expected: FAIL with `ModuleNotFoundError`, and `TypeError` for the `linux_packages` argument.

- [ ] **Step 3: Implement**

- Both scripts must run on Python 3.9: use `from __future__ import annotations`, and no `match`.
- `make_tarball` uses `tarfile` with `dereference=False`.
- Find ELF files in the smoke check by their first 4 bytes, `b"\x7fELF"`.
- **Notes:** add an "**Linux:**" install paragraph after the Windows one:
  - extract the `.tar.gz` anywhere and run `bin/rv`;
  - Rocky, Alma or RHEL 9 (x86_64);
  - `dnf install <packages joined by spaces>`.
- **`linux-runtime-packages.txt` starts with:** `tcsh mesa-libGL mesa-libGLU mesa-libEGL libglvnd-glx libX11 libXext
  libXrender libXi libXrandr libXcursor libXcomposite libXdamage libXtst libXxf86vm libxkbcommon libxkbcommon-x11
  libxkbfile xcb-util-wm xcb-util-image xcb-util-keysyms xcb-util-renderutil fontconfig freetype alsa-lib
  pulseaudio-libs nss libatomic`.
- **Lists:** Task 7 corrects both lists from the gate's output.
- **README:**
  - a package table row: `OpenRV-<version>-linux-rocky9-x86_64.tar.gz`, `ubuntu-latest` + `rockylinux:9`,
    Rocky/Alma/RHEL 9;
  - a Linux section on the two list files, and the rule: a missing library goes on the runtime list if Rocky 9.0
    BaseOS/AppStream has it, and is bundled otherwise.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest .github/release/tests -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add .github/release/package_linux.py .github/release/smoke_linux.py .github/release/linux-*.txt .github/release/release_meta.py .github/release/README.md .github/release/tests/
git commit -m "feat(release): Linux tarball, bundled libraries, run gate and notes"
```

### Task 6: `linux` and `linux-smoke` jobs

**Files:**
- Modify: `.github/workflows/release-builds.yml` (new jobs; `publish.needs`; notes step passes `--linux-packages-file`)
- Test: `.github/release/tests/test_workflow.py`

**Interfaces:**
- Consumes:
  - Task 2's `prepare` outputs and `RELEASE_BUILD`;
  - Task 3's patch dir;
  - Task 4's scripts;
  - Task 5's CLIs and list files.

- [ ] **Step 1: Write the failing tests**

```python
def test_linux_job_matches_upstream_rocky9():
    j = WF["jobs"]["linux"]
    assert j["runs-on"] == "ubuntu-latest" and j["timeout-minutes"] == 360 and j["needs"] == "prepare"
    assert j["container"]["image"] == "amd64/rockylinux:9"
    b = next(s for s in j["steps"] if s.get("uses") == "./.github/actions/build-linux")["with"]
    assert (b["rocky-version"], b["build-type"], b["qt-version"], b["cmake-version"], b["python-version"],
            b["vfx-platform"], b["extra_repo"]) == ("9", "Release", "6.5.3", "3.31.6", "3.11.8", "CY2025", "crb")

def test_linux_applies_shared_then_linux_patches_before_build(): ...
    # one run step names .github/release/patches then .github/release/patches-linux; its index < build step index

def test_linux_sets_initial_cache_from_container_workspace(): ...
    # a step appends RV_CMAKE_INITIAL_CACHE=$GITHUB_WORKSPACE/.github/release/release-options.cmake to GITHUB_ENV

def test_linux_smoke_runs_on_rocky_9_0_vault_without_epel(): ...
    # image rockylinux/rockylinux:9.0; a step mentions dl.rockylinux.org/vault/rocky/9.0; no step names epel or crb;
    # installs from linux-runtime-packages.txt; runs smoke_linux.py on the downloaded pkg-linux-x86_64

def test_publish_needs_linux_and_its_gate():
    assert set(WF["jobs"]["publish"]["needs"]) == {"prepare", "windows", "macos", "linux", "linux-smoke"}
```

Extend `test_decklink_secret_only_reaches_its_fetch_steps`, `test_decklink_fetch_knows_release_builds`,
`test_build_jobs_check_ffmpeg_codecs_after_build`, `test_build_jobs_check_output_plugins_after_build` and
`test_least_privilege` to cover `linux`. `check_output_plugins.py` must be called with `--platform linux` and
`${RV_DECKLINK_SDK_ZIP:+--require-decklink}`.

- [ ] **Step 2: Run them to verify they fail**

Run: `python -m pytest .github/release/tests/test_workflow.py -q`
Expected: FAIL with `KeyError: 'linux'`.

- [ ] **Step 3: Implement both jobs**

**`linux` job.** Container `env.PATH` and `volumes` are copied from upstream's Rocky 9 job. Steps, in order:

1. `dnf install -y git python3`.
2. Checkout with `submodules: recursive`.
3. Set `RV_CMAKE_INITIAL_CACHE`.
4. Apply both patch dirs.
5. DeckLink fetch, the same step as Windows.
6. `bash .github/release/install-ndi-sdk-linux.sh "$RUNNER_TEMP/ndi-sdk"`.
7. Build.
8. Check codecs.
9. Check output plugins.
10. `package_linux.py --bundle-list .github/release/linux-bundled-libs.txt`.
11. Upload `pkg-linux-x86_64`.

**`linux-smoke` job.** `needs: [prepare, linux]`, container `rockylinux/rockylinux:9.0`. Steps:

1. Rewrite `/etc/yum.repos.d/rocky*.repo` to the 9.0 vault baseurl, with `mirrorlist` commented out.
2. Checkout.
3. Download `pkg-linux-x86_64`.
4. Run `dnf install -y python3 $(grep -v '^#' .github/release/linux-runtime-packages.txt)`.
5. Run `python3 .github/release/smoke_linux.py --tarball dist/*.tar.gz --work "$RUNNER_TEMP/smoke"`.

**`publish` job:**
- add `linux` and `linux-smoke` to `needs`;
- the notes step passes `--linux-packages-file .github/release/linux-runtime-packages.txt`.

Update the header comment at the top of the workflow.

- [ ] **Step 4: Run tests and lint to verify they pass**

Run: `python -m pytest .github/release/tests -q && actionlint .github/workflows/release-builds.yml && shellcheck .github/release/*.sh`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add .github/workflows/release-builds.yml .github/release/tests/test_workflow.py
git commit -m "feat(release): build and gate the Rocky 9 Linux package"
```

### Task 7: CI proof (no publishing)

**Files:**
- Modify, as the runs require: `.github/release/linux-runtime-packages.txt`, `.github/release/linux-bundled-libs.txt`,
  `.github/release/install-ndi-sdk-linux.sh`, `.github/release/smoke_linux.py`, the Linux patch, with tests for any
  logic change.

- [ ] **Step 1: Push and dispatch without publishing**

Run: `git push origin studio/4.1`, then `gh workflow run release-builds.yml -R aramadan0096/OpenRV --ref studio/4.1`.
Pass no `publish` input: it defaults to false. Get `GH_TOKEN` from Git Credential Manager as in earlier work, and never
print it.
Expected: the run starts. `prepare` logs `publish=false` and a `4.1.0-dev-<sha7>` version.

- [ ] **Step 2: Read the Linux jobs' logs and fix until both are green**

Each `linux-smoke` failure names missing sonames. For each one, `dnf provides` on Rocky 9.0 decides:
- if BaseOS or AppStream has it, add the package to `linux-runtime-packages.txt`;
- otherwise add the soname to `linux-bundled-libs.txt`.

Also drop runtime packages that don't exist on 9.0. Re-dispatch after each fix. If `bin/rv -version` cannot run
headless, apply the spec's fallback (`ldd` plus plugin load only), and record the fallback in the README.
Expected: `linux` and `linux-smoke` succeed. Their logs show:
- "Output plugins present: NDI, BlackMagicDevices";
- `NDI SDK for Linux 6.`;
- the smoke check passing.

- [ ] **Step 3: Confirm the other jobs and publish**

Expected:
- Windows and both Macs are green, and the Macs restore their warm dependency cache (key unchanged).
- `publish` is skipped.
- Re-run cancelled arm64 jobs once the run completes, using `gh run rerun <id> --failed`.

- [ ] **Step 4: Download and inspect the Linux artifact**

Run: `gh run download <id> -n pkg-linux-x86_64 -D <scratch>`, then `tar -tzf` on it.
Expected: one `OpenRV-<version>/` top folder holding `bin/rv`, `plugins/Output/NDI.so` and `lib/libndi.so*`.

- [ ] **Step 5: Commit any fixes and record the run**

```bash
git add -A .github/release
git commit -m "fix(release): Linux runtime and bundled library lists from the Rocky 9.0 gate"
git push origin studio/4.1
```
