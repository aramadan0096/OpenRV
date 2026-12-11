# Automated release builds: Windows, macOS arm64, macOS x86_64 (Big Sur)

Status: draft for approval · 2026-12-10

## Intent

Artists in the studio need installable OpenRV builds without anyone compiling by hand. Some of them are on older
Intel Macs that can't go past macOS 11 Big Sur. A GitHub Actions workflow on the studio's public fork of OpenRV builds
three ready-to-install packages from upstream's stable release line and attaches them to a GitHub Release:

| Package | Runner | Runs on |
|---|---|---|
| `OpenRV-<ver>-windows-x86_64.zip` | `windows-2022` | Windows 10+ |
| `OpenRV-<ver>-macos-arm64.dmg` | `macos-15` | macOS 11+ (Apple Silicon) |
| `OpenRV-<ver>-macos-x86_64.dmg` | `macos-15-intel` | macOS 11+ (Intel) |

## Goals

- Build from upstream's stable release branch `RB-4.1.X-VFX2025` (v4.1.x), in Release configuration, on VFX
  platform CY2025 (Qt 6.5.3, Python 3.11).
- One new workflow builds all three packages.
- Pushing a release tag builds all three and publishes a GitHub Release with the packages and a `SHA256SUMS.txt`.
- A manual run ("Run workflow" button) builds all three and keeps them as workflow artifacts. It never publishes.
- Both macOS packages declare and honour a minimum of macOS 11.0. The build fails loudly when that isn't true.
- macOS apps are ad-hoc signed so they launch on Apple Silicon. Artists bypass Gatekeeper once, on first open.

## Non-goals

- Linux packages, Debug packages, the CY2024 and CY2026 platforms, and upstream `main` (the 5.0 development line).
- Developer ID signing, notarization, Windows code signing, or a Windows installer. A zip is enough for internal use.
- A working Tkinter GUI inside RV's Python. `import tkinter` must succeed, because RV's build checks it, but Tk
  windows don't need to open (decided by the user).
- Pushing anything to the upstream ASWF repository, or getting these changes accepted upstream.
- Deploying to artist machines. IT handles distribution from the Release page.

## Anti-goals (failure even if it "works")

- A Mac package that passes CI but won't launch on Big Sur. The verify gate and a manual test on a real Big Sur Mac
  both guard against this.
- A package that only works on the machine that built it, because it references `/opt/homebrew`, `/usr/local` or
  `/Users/runner`.
- Committed edits to files that upstream owns, such as `cmake/`, `src/`, the existing workflows, or
  `.github/actions/*`. Each one risks a conflict at every rebase onto a new upstream release. The only way to change
  upstream code is a patch applied at build time (below).
- Release builds triggered by accident when upstream's `vX.Y.Z` tags get pushed to the fork.

## Constraints and facts

- **Repo and branches.** The user creates a public fork of `AcademySoftwareFoundation/OpenRV`. Hosted runners are
  free and unlimited for public repos.
  - Upstream's stable releases live on release branches. `v4.1.0` exists only on `RB-4.1.X-VFX2025`, which is
    actively maintained (last commit 2026-12-04). `main` is already 5.0.
  - Every existing workflow job is gated on `github.repository_owner == 'AcademySoftwareFoundation'`, so none of them
    run on the fork. The exception is `conan-upload-deps.yml`, which only fires on PRs touching its paths.
- **What exists on `RB-4.1.X-VFX2025`.** `.github/actions/build-macos` and `.github/actions/build-windows` are
  composite actions, identical in shape to `main`'s.
  - Each one sets up its toolchain, builds the dependencies and `main_executable`, and runs `ctest`. Test failures
    are fatal on macOS and tolerated on Windows.
  - Each finishes with `cmake --install _build --prefix _install`. On macOS, `_install` contains `RV.app`.
  - Neither packages nor uploads anything.
  - The macOS Configure step passes exactly three fixed `-D` flags. The workflow can't add CMake options without a
    build-time patch.
- **Dependencies.** `RV_DEPS_PREFER_INSTALLED` defaults to OFF, so dependencies are built from source, not taken from
  Homebrew. The known exception is Python:
  - `src/build/make_python.py:238-289` calls `brew --prefix` for `readline`, `tcl-tk@8`, `xz` and `python-tk`, and
    links against those libraries.
  - Homebrew bottles target the runner's macOS (15), so they break Big Sur.
  - No existing step copies those libraries into Python's folder or the app; `patch_python_distribution` only
    bundles OpenSSL. That's why this design links them statically (below).
- **Deployment target.** Nothing in the build sets `CMAKE_OSX_DEPLOYMENT_TARGET`, and
  `rv_create_std_deps_vars.cmake` doesn't forward it. Today's Mac binaries require macOS 15.
- **Qt.** Qt 6.5 supports macOS 11 and later. Qt 6.8 (CY2026) needs macOS 12, which is why CY2026 is out. Qt 6.5 LTS
  ended on 2026-03-30, so it gets no more upstream security fixes. This is accepted for an internal viewer.
- **Upstream support.** Upstream OpenRV officially supports macOS 13 and later. Big Sur is below that floor, and no
  CI can prove a Big Sur launch because GitHub has no macOS 11 runner.
- **Intel runner retirement.** `macos-15-intel` is GitHub's last Intel image, supported until about August 2027.
  After that, the Intel package needs a self-hosted Intel Mac. That's out of scope here, but the README should say so.
- **Job limit.** GitHub-hosted jobs time out at 6 hours. Nothing in the repo shows a cold-cache build through these
  composite actions has ever run: upstream CI always has a warm cache, and its "skip cache on schedule" step sets an
  env var that the cache steps ignore. A cold build fitting in 6 hours is unproven.
- **Cache scope.** A tag run can restore caches saved on the fork's default branch, but not caches from other tags.
  The dependency cache key hashes `cmake/defaults/CYCOMMON.cmake`. The repo cache limit is 10 GB.
- **Action pins.** The repo pins third-party actions by commit SHA. Reuse the pins already in the repo:
  `actions/checkout@de0fac2e4500dabe0009e67214ff5f5447ce83dd # v6.0.2` and
  `softprops/action-gh-release@a06a81a03ee405af7f2048a818ed3f03bbf83c7b # v2.5.0`. Look up any new pins, such as
  upload-artifact and download-artifact, from their release pages. Don't write them from memory.

## Approaches considered

| | Approach | Trade-off |
|---|---|---|
| **A (chosen)** | New workflow plus release-only scripts that call the existing composite build actions unchanged. Big Sur is handled in the workflow; upstream code changes only through build-time patches. | Rebasing onto new upstream releases stays clean. Python needs a small workaround to avoid Homebrew's libraries. |
| B | Release-only copies of the composite build actions | Full control, but about 300 duplicated lines that drift from upstream's build. |
| C | Proper deployment-target support in the CMake dependency builds, plus custom library prefixes in `make_python.py`, as committed edits | Cleanest and upstreamable, but edits core build files, so every rebase conflicts. Most work. |

The user picked A. When Big Sur needs a change to upstream code, the user picked build-time patches over committed
edits or raising the Intel minimum.

## Design

### Branch model (decided: upstream's stable release branch)

- **Studio branch.** The fork carries `studio/4.1`, created from upstream `RB-4.1.X-VFX2025`. It holds only new
  files: the workflow, `.github/release/*` and this spec.
- **Default branch** (my call). Make `studio/4.1` the fork's default branch, for three reasons:
  - `workflow_dispatch` only shows up for workflows on the default branch;
  - tag runs can only restore caches saved on the default branch;
  - its `CYCOMMON.cmake` matches what gets tagged, so a manual run warms the cache that the next tag build uses.
- **Sync.** Fetch upstream, then rebase `studio/4.1` onto the updated `RB-4.1.X-VFX2025`. Because the branch
  contains only new files, conflicts should never happen. Do a manual run, then tag.
- **Cache invalidation rule.** The dependency cache key covers only the architecture, the platform and the
  `CYCOMMON.cmake` hash. A cache hit skips the whole dependency build, and an existing key is never overwritten.
  - Delete the macOS dependency caches with `gh cache delete` whenever any of these change: a build-time patch,
    `build-bigsur-deps.sh`, the deployment target, or upstream `cmake/dependencies/*` after a rebase.
  - Otherwise a tag can ship dependencies that don't match the tagged source.
  - `skip_deps_cache: true` doesn't help here: it also disables the save step, so it can't replace a stale entry.
  - The README documents this rule and the exact `gh cache list`/`gh cache delete` commands.
- **New upstream release line** (for example `RB-4.2.X-…`). Create `studio/4.2` from it, carry the release files
  across, and switch the default branch. Note that a future line on CY2026 or Qt 6.8 can't support Big Sur.

### Triggers and versioning

- `push: tags: ['studio-*']`. The trigger is broader than the format on purpose: a malformed tag still reaches
  `prepare` and is rejected with an explanation, instead of silently not running. Tag format: `studio-v<upstream-version>-<n>`, for example `studio-v4.1.0-1`, where
  `<upstream-version>` is the version in the tagged commit's `CMakeLists.txt` (`RV_MAJOR`/`MINOR`/`REVISION`). The
  prefix can't collide with upstream's `vX.Y.Z` tags.
- `workflow_dispatch` with one input, `skip_deps_cache` (default `false`). Dispatch runs never publish.
- Version string: for tags, the tag name minus `studio-`; for dispatch runs, `<upstream-version>-dev-<short-sha>`.
- `permissions: contents: read` at the top level. Only the publish job gets `contents: write`.
- `concurrency` per ref, without cancel-in-progress.

### Files (all new)

```
.github/workflows/release-builds.yml     # the workflow
.github/release/brew                     # brew shim (macOS)
.github/release/build-bigsur-deps.sh     # static xz, readline, Tcl/Tk at macOS 11.0
.github/release/apply-patches.sh         # applies .github/release/patches/*.patch, fails loudly
.github/release/patches/                 # build-time patches to upstream files (empty at first)
.github/release/verify-macos.sh          # deployment-target / linkage gate
.github/release/package-macos.sh         # ad-hoc sign + dmg
.github/release/package-windows.sh       # zip _install (+ VC++ runtime check)
.github/release/README.md                # how to release, sync, add a patch; artist install notes; known limits
```

### Build-time patches (decided)

`apply-patches.sh` runs right after checkout, in every build job, before any build step.

- It applies `.github/release/patches/*.patch` in name order, with `git apply --index --whitespace=nowarn`.
- If any patch fails to apply, it fails the job and names the patch.
- Patches never get committed as edits to upstream files. Each patch starts with a comment saying why it exists and
  which stage needed it.
- This is the only route for:
  - extra CMake options, which the composite action can't take (for example, a patch to its Configure line or to
    `cmake/defaults`);
  - fixing code that needs macOS 12 or later;
  - the `make_python.py` fallback, if the brew shim proves fragile.
- The directory starts empty. Patches are added only when stage 2 or stage 3 proves they're needed.

### Job: `windows` (windows-2022)

1. Check out the repo with submodules (recursive), then run `apply-patches.sh`.
2. Run `./.github/actions/build-windows` with exactly the inputs `ci-windows.yml` → `windows-pr` uses on
   `RB-4.1.X-VFX2025`: Release, Qt 6.5.3, Python 3.11, CMake 3.31.6, CY2025, MSVC component
   `14.40.17.10.x86.x64`, compiler `14.40.33807`.
3. Run `package-windows.sh` (msys2 shell).
   - It zips the contents of `_install` into `OpenRV-<ver>-windows-x86_64.zip`, with a top-level `OpenRV-<ver>/`
     folder.
   - It makes sure the MSVC runtime DLLs the binaries need are inside the package, or documents in the README that
     artists need the VC++ redistributable. Bundling is preferred.
4. Upload the zip as artifact `pkg-windows-x86_64`.

### Job: `macos` (matrix: `macos-15`/arm64 and `macos-15-intel`/x86_64)

Job-level `env: MACOSX_DEPLOYMENT_TARGET: "11.0"`. Composite-action steps inherit it. clang, CMake (which seeds
`CMAKE_OSX_DEPLOYMENT_TARGET` from it), autotools, Python's configure, b2 and ffmpeg's configure should honour it.
That expectation is unproven until the verify gate passes; where a dependency ignores it, fix it with a build-time
patch.

1. Check out the repo with submodules (recursive), then run `apply-patches.sh`.
2. **Big Sur Python deps.** Run `build-bigsur-deps.sh`.
   - It builds xz (liblzma), readline (with ncurses if needed) and Tcl/Tk 8.6 from source, as static libraries
     only, with `MACOSX_DEPLOYMENT_TARGET=11.0`, into `$RUNNER_TEMP/bigsur-deps` (include, lib, lib/pkgconfig).
   - Static linking means Python's `_lzma`, `readline` and `_tkinter` modules embed the code, so there's nothing
     extra to bundle or relocate.
   - The Tcl/Tk script libraries aren't shipped, because Tkinter only needs to import. Tk should be built without X11
     (Aqua) or in whatever way gives a clean static `_tkinter` link.
   - Pin source versions to what Homebrew ships for those formulae.
   - Cache the prefix keyed on the script hash plus the architecture.
3. **brew shim.** Prepend `.github/release/` to `$GITHUB_PATH`.
   - The shim answers `brew --prefix readline|tcl-tk@8|xz|python-tk` with `$RUNNER_TEMP/bigsur-deps`.
   - Every other command passes through to the real `brew`, so the composite action's `brew install …` keeps working.
   - Verify in the logs that Python's configure picks up the static archives, not dylibs. With only `.a` files in the
     prefix, the linker can't choose a dylib from there.
4. Run `./.github/actions/build-macos` with the inputs `ci-macos.yml` → `macos-pr` uses on `RB-4.1.X-VFX2025`:
   Release, Qt 6.5.3 (`6.5`), Python 3.11, CMake 3.31.6, CY2025, plus `skip_deps_cache` from the dispatch input
   (`false` on tags).
5. **Verify** (`verify-macos.sh <app>`, `if: always()`, `continue-on-error: true`, outcome recorded). `<app>` is
   `_install/RV.app`. If the composite action stopped before install, for example on a fatal `ctest` failure, `<app>`
   falls back to the staged app under `_build/stage/app`, so a failed run still yields a report.
   - Check every Mach-O file under `RV.app` (detected by magic, not by extension): executables, dylibs,
     frameworks, Qt plugins, Python `.so` files.
   - The minimum OS from `LC_BUILD_VERSION` (`minos`) or `LC_VERSION_MIN_MACOSX` must be ≤ 11.0.
   - Every `otool -L` dependency must start with `@rpath/`, `@loader_path/`, `@executable_path/`, `/usr/lib/` or
     `/System/`.
   - No `LC_RPATH` may point under `/opt/homebrew`, `/usr/local`, `/Users/` or the workspace.
   - `lipo -archs` must contain the matrix architecture.
   - Also run `"$RV.app/Contents/…/python3" -c "import lzma, readline, tkinter, ssl, sqlite3"` with
     `DYLD_PRINT_LIBRARIES`, and fail on any library loaded from `/opt/homebrew` or `/usr/local`.
   - The script reports all offenders in one pass, writes `verify-report.txt`, and exits non-zero if there are any.
6. **Package** (`package-macos.sh`). Run `codesign --force --deep --sign - RV.app`, then
   `codesign --verify --deep --strict RV.app`. Then run `hdiutil create -format UDZO` on a folder containing
   `RV.app` and an `Applications` symlink, giving `OpenRV-<ver>-macos-<arch>.dmg`. Re-signing is mandatory: staging
   runs `install_name_tool`, which invalidates signatures, and arm64 kills unsigned code.
7. **Upload** the dmg as artifact `pkg-macos-<arch>`, and `verify-report.txt` as `verify-macos-<arch>`. The `pkg-` prefix lets
   publish download only packages. Upload with `if: always()` whenever the files
   exist. A failed run is still worth hours, so keep its outputs.
8. If the verify step failed, fail the job, so that publish can't run.

### Job: `publish` (ubuntu-latest, tag pushes only, needs `windows` and `macos`)

1. Download all artifacts and generate `SHA256SUMS.txt`.
2. Run `softprops/action-gh-release` (pinned above) with `tag_name: ${{ github.ref_name }}` and `draft: false`.
   Attach the three packages plus the checksums. Re-running a tag replaces the existing assets
   (`overwrite_files`, my call).
3. Release body, generated in the workflow:
   - upstream version, branch and commit SHA;
   - Qt, Python and VFX platform versions;
   - minimum macOS 11;
   - the list of build-time patches applied;
   - first-open instructions: right-click › Open, or `xattr -dr com.apple.quarantine /Applications/RV.app`; on
     Windows, SmartScreen › More info › Run anyway.

### Rollout in stages

Each stage must be green before the next.

1. **Pipeline and timing.** The workflow, the Windows and macOS builds, packaging and publishing, run from a cold
   cache. The macOS floor stays as it is today. The verify gate runs in report-only mode, showing how far from Big
   Sur the app is. Record how long each job takes.
2. **Big Sur floor.** Turn on `MACOSX_DEPLOYMENT_TARGET`, the static Python deps and the shim. Make the gate
   enforcing.
   - Delete the stage-1 dependency caches first, with `gh cache delete`. Only deleting works: a
     `skip_deps_cache: true` run doesn't save, and existing keys are never overwritten. The key ignores the
     deployment target, so stale macOS 15 dependencies would otherwise get reused.
   - Add build-time patches only where needed, then iterate until the gate passes on both architectures.
3. **Acceptance on real hardware.** The studio tests a release on a Big Sur Intel Mac and an Apple Silicon Mac
   (launch, open an EXR sequence and a MOV, play, open the Python console), and on Windows 10/11.

### Iteration

Before `studio/4.1` is the fork's default branch, `workflow_dispatch` isn't available. Develop on a branch with a
temporary `push: branches: [<dev-branch>]` trigger, and remove it before merging into `studio/4.1`. Each cold Mac
build takes hours, so batch fixes per run.

## Acceptance criteria

- Pushing `studio-v4.1.x-N` produces a GitHub Release with three packages and `SHA256SUMS.txt`, with no manual steps.
- A manual run produces the same three packages as artifacts and publishes nothing.
- The verify gate passes on arm64 and x86_64, which proves `minos` ≤ 11.0 and no Homebrew or absolute references.
- On a real Big Sur Intel Mac, RV launches, plays media and opens the Python console. The same holds on an Apple
  Silicon Mac and on Windows 10/11.
- Every build job finishes within the 6-hour limit from a cold cache.

## Risks

- **A cold build exceeds 6 hours,** most likely on Intel. Stage 1 measures it. If it happens, stop and bring it back
  to the user, because the fixes change the approach: splitting the dependency and app builds into separate jobs
  means copying the composite action (approach B), or using a self-hosted runner.
- **Newer-than-11 API usage** in OpenRV or a dependency, which compiles but crashes on Big Sur. Mitigation: grep the
  build logs for `-Wunguarded-availability` warnings ("is only available on macOS 12"), fix them with build-time
  patches, and do the stage-3 hardware test.
- **The Python shim is fragile** if upstream changes `make_python.py`. Fallback: a build-time patch adding env-var
  overrides for the four prefixes.
- **Other hidden Homebrew linkage** besides the four known libraries. The verify gate and the
  `DYLD_PRINT_LIBRARIES` check find it. Fix each case in `build-bigsur-deps.sh` and the shim, or with a patch.
- **Two likely stage-2 offenders.**
  - pip may install prebuilt wheels tagged for the runner's macOS (15) rather than for 11. The verify gate covers
    their `.so` files.
  - On Intel runners, `/usr/local` is a default search path, so Homebrew libraries such as gettext or gdbm can leak
    into Python modules.
- **Upstream changes to the composite actions or to patched files** can break the release build. A patch that no
  longer applies fails loudly. Mitigation: do a manual run after every rebase, before tagging.
- **Intel runner retirement** (about August 2027) and **Qt 6.5 out of LTS** are known and accepted.

## Left to the builder

- The scripting language (bash or Python 3) for the helper scripts.
- The exact source versions and configure flags of xz, readline, ncurses and Tcl/Tk.
- New action SHA pins. Look them up; don't recall them.
- Signing inside-out instead of `--deep`, if `--deep` causes trouble.
- Cosmetics: the dmg layout and volume icon.
- Whether to bundle the VC++ runtime or document the redistributable; bundling is preferred.
- Tag pushes and `dorny/paths-filter`: the composite action runs that step on every Release build, whatever
  `skip_deps_cache` says. If it errors on a tag push, fix it with a build-time patch to the composite action, for
  example by giving it an explicit `base`. Design for cold builds; the cache is a bonus.

## Calls made by the author, not the user (check these)

- One workflow file with three build jobs and a publish job, not three separate workflow files.
- `studio/4.1` becomes the fork's default branch.
- Tag prefix `studio-v`.
- Dispatch runs never publish.
- Re-running a tag overwrites the release assets.
- Python's helper libraries are linked statically.
- Windows packages bundle the VC++ runtime.
- A cold build over 6 hours is a stop-and-ask point, not something the builder works around alone.

## Amendment 2026-12-11: codecs

Decided by the user after the first Windows build:

- All three packages turn on every FFmpeg codec upstream keeps off by default. That covers the
  non-free lists in `cmake/dependencies/ffmpeg.cmake` and RV's runtime block list in
  `src/lib/image/mio_ffmpeg/init.cpp` (HEVC, MPEG-2, SVQ, ProRes variants). The list lives in
  `.github/release/release-options.cmake`, loaded as CMake's initial cache through build-time
  patch 0002, which also adds that file's and the patches' hashes to the macOS dependency cache
  key. Patch 0003 keeps FFmpeg's VP9 parser, without which the VP9 decoder is silently dropped.
  A post-build step (`check_ffmpeg_codecs.py`) fails the job if the built FFmpeg lacks a codec.
- Apple's ProRes SDK is used on Windows when the `PRORES_SDK_URL` secret exists (the user is
  requesting the SDK from Apple). Until then, Windows uses FFmpeg's own ProRes decoder. Apple Silicon
  Macs use VideoToolbox; Intel Macs use FFmpeg's software decoder.
- Releases stay public. The studio has accepted the licensing responsibility.
