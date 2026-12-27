# Studio release builds

The `Studio Release Builds` workflow (`.github/workflows/release-builds.yml`) builds OpenRV from
upstream's stable `RB-4.1.X-VFX2025` line and produces four packages:

| Package | Runner | Runs on |
|---|---|---|
| `OpenRV-<version>-windows-x86_64.zip` | `windows-2022` | Windows 10+ |
| `OpenRV-<version>-macos-arm64.dmg` | `macos-15` | macOS 11+ (Apple Silicon) |
| `OpenRV-<version>-macos-x86_64.dmg` | `macos-15-intel` | macOS 11+ (Intel) |
| `OpenRV-<version>-linux-rocky9-x86_64.tar.gz` | `ubuntu-latest` + `rockylinux:9` container | Rocky/Alma/RHEL 9 (x86_64) |

Design: `docs/superpowers/specs/2026-12-10-release-builds-design.md`.

## Branches

- `studio/4.1` is the fork's **default branch**. It is upstream `RB-4.1.X-VFX2025` plus new files
  only: the workflow, `.github/release/*`, and the design docs. It must never contain edits to
  upstream files.
- Remotes: `origin` is the studio fork (`aramadan0096/OpenRV`) and `upstream` is ASWF. Never push to
  `upstream`.

## Cutting a release

Actions › Studio Release Builds › Run workflow, on the default branch (`studio/4.1`), with
**Publish release** ticked. The run builds every package and, only when every build and check
passes, tags the built commit `studio-v<X.Y.Z>-<n>` and publishes a GitHub Release with the
packages, `SHA256SUMS.txt` and generated notes. `<X.Y.Z>` comes from `CMakeLists.txt`; `<n>` is one
more than the highest existing `studio-v<X.Y.Z>-*` tag, so it counts studio rebuilds of the same
upstream version. The number is chosen when the run starts but the tag is created only at the
end, so a failed run uses up no number. Re-running a failed publish job replaces the assets.

- Unticked, Run workflow builds the packages as workflow artifacts and publishes nothing.
- Ticked on any other branch, the first job stops within minutes and nothing is published.
- A publishing run needs the `DECKLINK_SDK_URL` secret, so a release never lacks DeckLink output.
- If the tag already exists on a different commit (say, pushed by hand during the build), the
  publish job stops before creating anything.

Alternatively, tag and push by hand:

```sh
git tag studio-v<X.Y.Z>-<n>      # e.g. studio-v4.1.0-1; X.Y.Z must match CMakeLists.txt
git push origin studio-v<X.Y.Z>-<n>
```

The tag run publishes the commit it tags, on any branch. Any tag starting with `studio-` starts
the workflow, and the first job rejects it within minutes if it's malformed (e.g. `studio-4.1.0`,
missing the `v`) or if its version doesn't match the tagged `CMakeLists.txt`. Delete a rejected
tag with `git push origin :refs/tags/<tag>`.

## Syncing with upstream

```sh
git fetch upstream
git checkout studio/4.1
git rebase upstream/RB-4.1.X-VFX2025
git push --force-with-lease origin studio/4.1
```

Then do a run without Publish release before publishing. A build-time patch that no longer applies fails the
`prepare` job within minutes (`test_build_patches.py`) and names the patch. When upstream
backports a fix that a patch carries, delete that patch.

## Cache invalidation rule

The macOS dependency cache key covers only the architecture, the VFX platform and the
`cmake/defaults/CYCOMMON.cmake` hash. A cache hit skips the whole dependency build, and an
existing key is never overwritten. **Delete the macOS dependency caches** whenever any of these
change:

- `.github/release/build-bigsur-deps.sh`;
- `MACOS_MIN_VERSION` or `BIGSUR_FLOOR` in the workflow;
- upstream `cmake/dependencies/*`, after a rebase.

Build-time patches (`.github/release/patches/`) and `.github/release/release-options.cmake`
need no manual step: patch 0002 adds their hashes to the key, so changing either starts a fresh
cache by itself.

```sh
gh cache list -R <owner>/<fork> --key macos-
gh cache delete <key> -R <owner>/<fork>    # each macos-<arch>-CY2025-<hash>-dependencies key
```

Alternatively, use the web UI: Actions › Caches. A run with `skip_deps_cache: true` does **not**
fix a stale cache, because it doesn't save one.

## Adding a build-time patch

Upstream files are never edited in git. A change to upstream code ships as a patch applied at
build time:

1. Make the change in a scratch checkout of `studio/4.1`.
2. Run `git diff > .github/release/patches/NNNN-short-reason.patch`. Patches apply in name order.
3. Start the patch file with a comment saying why it exists and which stage needed it. `git apply`
   ignores text before the first `diff --git` line.
4. Revert the scratch change, commit only the patch, and delete the macOS dependency caches (see
   the rule above).

A patch that only touches the Linux build goes in `.github/release/patches-linux/` instead. Only
the Linux job applies it, after `patches/`. Keeping it out of `patches/` keeps it out of the macOS
cache key, so Linux work never forces a cold Mac rebuild (Intel ≈ 4 h 15 min). For the same reason,
avoid Linux-only changes to `release-options.cmake`.

## Linux

The `linux` job builds in upstream's `amd64/rockylinux:9` container through upstream's
`build-linux` action (with `patches-linux/`), installs NDI's latest 6.x SDK for Linux, and packages
`_install` with `package_linux.py`. There is no Linux dependency cache, as upstream: a Linux build
takes about 1.5–2 h, in parallel with the Macs.

The `linux-smoke` job is the run gate. It unpacks the tarball on a bare **Rocky Linux 9.0** (repos
pinned to the 9.0 vault, no EPEL or CRB), installs `linux-runtime-packages.txt`, and fails if `ldd`
finds a missing library or a too-new symbol version (`GLIBC_x not found`), or if `bin/rv -version`
can't start headless. A library the package itself ships (PySide6's `libshiboken6`) counts as found.
Passing on 9.0 means the package runs on every 9.x. Three lists decide what artists' machines need:

- `linux-runtime-packages.txt`: packages from Rocky 9 BaseOS/AppStream that the machine installs.
  The release notes print them as one `dnf install` line.
- `linux-bundled-libs.txt`: libraries the package carries in `lib/` because Rocky 9.0 has them only
  in EPEL or CRB, which managed RHEL machines often can't enable: `libxcb-cursor` (for Qt's X11
  plugin). The `linux` job installs them by soname before the build, so a name no package provides
  fails in minutes. `package_linux.py` refuses graphics driver, display, Mesa and C runtime
  libraries (`libGL`, `libEGL`, `libX11`, `libxcb`, `libOSMesa`, `libLLVM`, glibc...).
- `linux-ldd-ignore.txt`: optional files that may stay unloadable, each with the sonames it may miss
  and why: Qt plugins RV never loads (GTK3 theme, GStreamer, SQL drivers, printing, speech, NFC),
  Python's tkinter, NDI's file-recording library, and `rvio_sw`'s OSMesa. The gate prints these as
  warnings.

`rvio` needs an X display (Xvfb on a render node) and a GL driver; with only Qt's offscreen
platform it crashes creating its GL context. `rvio_sw`, the software-GL `rvio`, needs the
machine's own OSMesa, matched to its Mesa: `mesa-compat-libOSMesa` (AppStream on current 9.x) or
`mesa-libOSMesa` (CRB on older 9.x). The build image's newer OSMesa, bundled, crashed on 9.0.

When the gate reports `libfoo.so.N not found`, run `dnf provides '*/libfoo.so.N'` on Rocky 9.0:
if BaseOS or AppStream provides it, add that package to the runtime list; otherwise add the soname
to the bundled list. Add an ignore line only for a file RV never loads. None of these lists is in
the macOS cache key.

## Moving to a new upstream release line

When upstream opens a new release line (e.g. `RB-4.2.X-…`):

1. Create `studio/4.2` from it.
2. Copy over `.github/workflows/release-builds.yml`, `.github/release/` and `docs/superpowers/`.
3. Update `UPSTREAM_BRANCH`, the build inputs (check that line's `ci-macos.yml` and
   `ci-windows.yml`) and this README.
4. Make `studio/4.2` the default branch.

A line on the CY2026 platform or later (Qt 6.8+) can't support Big Sur.

## Codecs

Every FFmpeg codec upstream turns off by default is turned on, on all three packages. That
includes the decoders for AAC, AC-3/E-AC-3, Bink, DNxHD, DV, HEVC/H.265, MPEG-2, ProRes and
ProRes RAW, QuickTime RLE, Sorenson (SVQ1/3) and VP9, and the encoders for AAC, DNxHD, DV,
ProRes and QuickTime RLE. Upstream switches codecs off in two places, and both are handled:

- FFmpeg's build flags. The list lives in `.github/release/release-options.cmake`, which the
  build actions load as CMake's initial cache (patch 0002). Patch 0003 keeps FFmpeg's VP9 parser,
  without which FFmpeg silently leaves out the VP9 decoder.
- RV's runtime block list in `src/lib/image/mio_ffmpeg/init.cpp` (HEVC, MPEG-2, SVQ, the ProRes
  variants). It reads the same decoder list.

If upstream adds a codec to either list, the prepare job's tests fail until the codec is added to
`release-options.cmake`. After each build, the "Check FFmpeg codecs" step reads the FFmpeg that
was actually built and fails the job if a codec is missing. The studio decided on 2026-12-11 to ship these in its public
releases. Upstream's legal notice is in `docs/build_system/config_common_build.md`.

**ProRes:** Apple Silicon Macs decode ProRes through VideoToolbox. Intel Macs use FFmpeg's
software decoder (upstream turns VideoToolbox off on Intel). Windows uses
FFmpeg's own ProRes decoder until Apple's ProRes SDK is added. To add the SDK:

1. Get the Windows SDK zip from Apple (email prores@apple.com).
2. Host it at a **direct download link** that only the studio knows: one that returns the zip
   itself, not a sign-in page. Never commit the zip, because this fork is public.
3. In the fork, go to Settings › Secrets and variables › Actions:
   - add the secret `PRORES_SDK_URL` with that link;
   - optionally add the variable `PRORES_SDK_VERSION`, set to the SDK's version from Apple's file
     name (e.g. `15B54`).
4. Run the workflow. The Windows job's "Fetch Apple ProRes SDK" step should say it downloaded the
   SDK. Without the secret, the step only posts a notice.

## Video output

All three packages ship upstream's two video output plugins (decided 2026-12-25): `BlackMagicDevices`
for Blackmagic DeckLink cards (review-room and desk monitors) and `NDI` for viewing over the network.
Upstream builds each one only when it finds the SDK, and otherwise just warns, so the "Check output
plugins" step fails the job when a plugin or NDI's runtime library is missing from the installed app.

**DeckLink.** Blackmagic's SDK download sits behind a sign-up form and its links expire within hours,
so the zip is hosted by the studio. Each build job's "Fetch Blackmagic DeckLink SDK" step downloads it
from the secret `DECKLINK_SDK_URL` (a Dropbox link ending in `dl=1`, so Dropbox sends the file rather
than a preview page) and checks its SHA-256. Without the secret, runs that publish nothing build without DeckLink
and post a notice; publishing runs fail, so a release never silently lacks it. To move to a new SDK:

1. Download the new `Blackmagic_DeckLink_SDK_<version>.zip` from Blackmagic and upload it in place of
   the old one (or update the secret with the new link). Never commit it: this fork is public.
2. In Settings › Secrets and variables › Actions › Variables, set `DECKLINK_SDK_VERSION` (e.g. `15.1`)
   and `DECKLINK_SDK_SHA256` (`sha256sum` of the zip). Both default to the 15.0 zip. Upstream's
   plugin needs SDK 15.0 or newer (commit 48b42f01), although its build guide still names 14.1.

Artists who use DeckLink output install Blackmagic Desktop Video 15.0 or newer; the DeckLink API lives in that
driver.

**NDI.** The Windows job installs NDI's latest 6.x SDK from NDI's public link and logs its version.
The macOS jobs install NDI 5.6.1, pinned by SHA-256: NDI 6.4's `libndi.dylib` needs macOS 13, which
would break the Big Sur floor, and the check step fails if the bundled library ever needs more than
`MACOS_MIN_VERSION`. RV's plugin uses only NDI functions that NDI 5.6.1 has. NDI installs outside `_build`, so it
never reaches the Actions cache; patch 0006 keeps the DeckLink (and ProRes) SDK out of it.

NDI® is a registered trademark of Vizrt NDI AB. https://ndi.video/

## Installing (for artists)

**macOS:** open the `.dmg` and drag RV to Applications. The app is ad-hoc signed, so the first
launch needs right-click › Open (then Open again). Alternatively run:

```sh
xattr -dr com.apple.quarantine /Applications/RV.app
```

**Windows:** unzip anywhere and run `bin\rv.exe`. If SmartScreen warns, click More info › Run
anyway.

## Known limits

- Big Sur (macOS 11) is below upstream OpenRV's supported floor (macOS 13). It works only
  because of this workflow's macOS 11 deployment target and verify gate, plus testing on real
  hardware.
- The floor needs `BIGSUR_FLOOR: 'true'`. Builds made with it off need the runner's macOS (15).
  With it on, patch 0004 unlinks Homebrew's gettext, gdbm, zstd and xz, so FFmpeg is built without
  lzma, Boost.Iostreams without zstd, and Python without `dbm.gnu`. The macOS packages also leave
  out Qt's ODBC and PostgreSQL SQL drivers.
- Homebrew no longer has Intel bottles, so the Intel job compiles any formula it installs, and any
  outdated dependency of one, from source. Patch 0004 drops the formulae the build doesn't use
  (`black`, `clang-format`, `ccache`, `python`, `python-tk`, `glew`); with them, the brew step alone
  took more than 5 hours. It installs `meson` with pip, because the formula pulls in python@3.15. `HOMEBREW_NO_INSTALL_UPGRADE` doesn't help: it skips only formulae named on
  the command line, not their dependencies.
- Patch 0005 passes the deployment target to the `xcodebuild` that builds Breakpad's `dump_syms`.
- `macos-15-intel` is GitHub's last Intel runner, supported until about August 2027. After that,
  the Intel package needs a self-hosted Intel Mac.
- Qt 6.5 LTS support ended on 2026-03-30, so it gets no more upstream security fixes.
- Tkinter imports inside RV's Python, but can't open windows (the Tcl/Tk script libraries aren't
  shipped).
- Build durations (full builds, no dependency cache, run of 2026-12-11): Windows 1 h 35 min to
  2 h 25 min (it has no dependency cache, so every run is a full build), macOS arm64 about
  1 h 15 min, macOS x86_64 about 4 h 15 min. macOS runs with a warm dependency cache should be
  shorter; that is not yet measured.
- Apple's ProRes SDK path is untested until the `PRORES_SDK_URL` secret is added.
- DeckLink output isn't supported on Big Sur Macs: current Desktop Video drivers need a newer macOS.
  The studio decided (2026-12-25) that only Windows or newer Macs drive DeckLink cards.
- Windows NDI follows NDI's "latest 6.x" link, so a new NDI release can change the Windows build
  without a change here (the step logs which version it installed).

## Local development

```sh
python -m venv .venv && .venv/bin/pip install -r .github/release/requirements-test.txt
.venv/bin/python -m pytest .github/release/tests -q
.venv/bin/actionlint .github/workflows/release-builds.yml
.venv/bin/shellcheck .github/release/*.sh
```
