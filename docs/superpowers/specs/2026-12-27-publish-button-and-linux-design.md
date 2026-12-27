# Release builds: a publish button, and a Linux (Rocky 9) package

Status: approved · 2026-12-27

Extends [2026-12-10-release-builds-design.md](2026-12-10-release-builds-design.md) and
[2026-12-25-video-output-design.md](2026-12-25-video-output-design.md). Every constraint there still holds: upstream
files change only through build-time patches, the fork is public, SDK links and zips never reach a log or a commit,
Macs are ad-hoc signed, and both macOS packages run on macOS 11 Big Sur.

## Intent

The studio wants to publish a release when it decides to, not on every push, and without using git on the command
line. It also has Linux workstations on Rocky/Alma/RHEL 9 that need RV, with the same codecs and video output as the
other three packages.

## Goals

- Actions › Studio Release Builds › Run workflow gets a **Publish release** checkbox (off by default). Ticked, the run
  builds all packages and, only if every build and check passes, creates the next tag and a GitHub Release holding all
  four packages, `SHA256SUMS.txt` and the notes. Unticked, it builds and publishes nothing, as today.
- Pushing a `studio-v<X.Y.Z>-<n>` tag keeps working exactly as today.
- A fourth package, `OpenRV-<version>-linux-rocky9-x86_64.tar.gz`, built on Rocky Linux 9 with the same FFmpeg codec
  settings and the `NDI` and `BlackMagicDevices` output plugins as the other three.
- A Linux package that builds but would not start on a Rocky 9 machine fails the run, so it never reaches a release.

## Non-goals

- Publishing automatically when upstream changes. A person decides when to release.
- Linux packages for Rocky/RHEL 8, Ubuntu/Debian or aarch64. The studio runs the 9 family on x86_64.
- A Linux dependency cache. Upstream keeps none (its comment: the 10 GB Actions cache can't hold all platforms), and
  the fork's cache already holds the macOS and Windows ones. Linux builds cold every time; upstream's last five
  Rocky 9 runs took 1 h 34 min to 1 h 54 min, well under the Intel Mac's 3.5–4 h, so it does not lengthen a release.
- Apple's ProRes SDK on Linux. Apple ships it as a separate Linux zip; until the studio has one, FFmpeg's own ProRes
  decoder is used (the same as Windows today, since `PRORES_SDK_URL` is not set).
- Shipping Blackmagic Desktop Video for Linux; machines with a card install it, as on the other platforms.

## Anti-goals

- A release published by the button from any branch but the fork's default branch. (A tag push publishes the commit
  it tags, as today: whoever can push a tag already has write access.)
- A build number used twice, or a tag that points at a different commit than the packages were built from.
- A release missing a platform, or missing DeckLink because the SDK link broke.
- A Linux package that passes CI and then fails to start on an artist's Rocky/Alma/RHEL 9 machine, of any 9.x point
  release, for a missing library, or that needs IT to enable EPEL or CRB.

## What exists

- [release-builds.yml](../../../.github/workflows/release-builds.yml) runs on `push: tags: studio-*` and on
  `workflow_dispatch` (input `skip_deps_cache`). `prepare` tests the release scripts, lints, and computes the version
  with `release_meta.py version`: a tag gives `v4.1.0-1` from `studio-v4.1.0-1` (checked against `CMakeLists.txt`),
  anything else gives `4.1.0-dev-<sha7>`. Package file names carry the version.
- `publish` runs only for a `studio-v*` tag push. It downloads the `pkg-*` artifacts, writes `SHA256SUMS.txt` and the
  notes, and calls `softprops/action-gh-release` with `tag_name: ${{ github.ref_name }}`. No tag has ever been pushed,
  so no release exists yet.
- The "release builds must include DeckLink" rule lives in `fetch-decklink-sdk.sh`, keyed on `GITHUB_REF_TYPE=tag`.
- Concurrency group `release-builds-${{ github.ref }}`, `cancel-in-progress: false`: runs on the same branch queue.
- Upstream's [ci-linux.yml](../../../.github/workflows/ci-linux.yml) builds CY2025 Release in an `amd64/rockylinux:9`
  container on `ubuntu-latest` (PATH override, host-tool volumes it deletes for disk space) through the composite
  action [build-linux](../../../.github/actions/build-linux/action.yml): Qt 6.5.3, CMake 3.31.6, Python 3.11.8,
  `extra_repo: crb`. That action configures without `-C`, runs ctest, then deletes `_build/RV_DEPS_*` and
  `_build/_deps` before `cmake --install _build --prefix _install`.
- Patch 0002 adds `-C "$RV_CMAKE_INITIAL_CACHE"` to the Windows and macOS build actions only. It also makes the macOS
  dependency cache key hash `release-options.cmake` and `.github/release/patches/*.patch`, so any new or changed file
  there forces a cold macOS dependency build (Intel ≈ 4 h 15 min).
- `check_ffmpeg_codecs.py --build-dir _build` reads `_build/RV_DEPS_FFMPEG/src/config_components.h`, which the Linux
  action deletes. `check_output_plugins.py` knows `windows` and `macos` layouts only.
- On Linux, upstream finds NDI under `$NDI_SDK_ROOT` (`lib/x86_64-linux-gnu`), copies its lib directory into the
  package's `lib/`, and stages output plugins in `plugins/Output`. `bmd.cmake` has a Linux branch, and the DeckLink
  15.0 zip carries `Linux/include`.

## Approaches

**What starts a release** (the studio chose 1):

1. **Run workflow + Publish checkbox.** One click, no git; the workflow names the tag itself.
2. Keep tag push only. Nothing to build, but each release needs `git tag` and `git push`.
3. Create the release on GitHub's Releases page; the workflow attaches packages. The release sits empty for ~4 h.
4. Publish automatically when upstream's branch moves. Releases go out untested, and a patch conflict fails the run.

**Where Linux lives** (the studio chose 1):

1. **A job in `release-builds.yml`.** One click builds four packages in parallel; one release, one `SHA256SUMS.txt`,
   one version. A Linux failure blocks the release like any other platform's.
2. A separate workflow. Its own button and either its own Linux-only release or attaching to the latest one, with
   the version and checksum logic duplicated.

**How Linux is built:** one sensible way: the same pattern as Windows and macOS, the upstream composite action plus a
build-time patch. Copying the action's ~250 lines into the workflow would drift from upstream.

## Design

### Publish button

- `workflow_dispatch` gains `publish`: `type: boolean`, `default: false`, described as "Publish a GitHub release
  (default branch only)". Read it as `inputs.publish`.
- `prepare` decides three outputs: `version`, `tag`, `publish`.
  - Tag push: as today; `tag` is the pushed tag, `publish=true`.
  - Dispatch with `publish` ticked: fail within minutes with a clear message unless `github.ref_name` is the
    repository's default branch (`github.event.repository.default_branch`, so a future `studio/4.2` needs no edit).
    Otherwise `N` = 1 + the highest `n` among existing `studio-v<upstream>-<n>` tags on `origin` (1 if none);
    `tag=studio-v<upstream>-N`, `version=v<upstream>-N`.
  - Anything else: `version=<upstream>-dev-<sha7>`, `publish=false`.
  - The next-number logic is a pure function in `release_meta.py` that takes the existing tag names and the upstream
    version, with its own tests (no tags, gaps, other upstream versions, malformed names ignored).
- "Release build" means `publish=true`, not "is a tag". The DeckLink rule in `fetch-decklink-sdk.sh` keys off that
  (passed to build jobs from `prepare`), so a publishing dispatch without `DECKLINK_SDK_URL` fails just like a tag build.
- `publish` runs when `needs.prepare.outputs.publish == 'true'` and needs every build job and the Linux run gate.
  Before creating anything it checks the tag: absent, or already pointing at `github.sha`; any other commit fails the
  job. It then calls `softprops/action-gh-release` with `tag_name` from `prepare` and `target_commitish: ${{ github.sha }}`
  (otherwise the tag would land on whatever the branch head is hours later). The tag is created only here, so a failed
  run uses up no number.
- A tag created with `GITHUB_TOKEN` does not start another workflow run (GitHub's documented rule), so there is no
  second build. Publishing runs on the same branch queue behind each other, so the second one reads the first's tag.
- The operator README's "Cutting a release" becomes: Run workflow on the default branch, tick Publish release. Tag
  push stays documented as the alternative.

### Linux job

- Job `linux` on `ubuntu-latest`, container `amd64/rockylinux:9`, with upstream's PATH override and host-tool volumes,
  `timeout-minutes: 360`, `RV_CMAKE_INITIAL_CACHE` pointing at `release-options.cmake`. Steps: install git; check out
  with submodules; apply patches; fetch the DeckLink SDK (same script and secret); install the NDI SDK for Linux;
  build with `./.github/actions/build-linux` using upstream's Rocky 9 CY2025 Release values; check codecs; check output
  plugins; package; upload `pkg-linux-x86_64`.
- **Linux-only patch** in a new folder, `.github/release/patches-linux/` (e.g. `0001-build-linux-release-options.patch`),
  applied only by the Linux job, after the shared `patches/`. Keeping it out of `patches/` keeps it out of the macOS
  cache key, so Linux work never forces a cold Mac build. It passes `-C "$RV_CMAKE_INITIAL_CACHE"` to configure when
  the variable is set, the same way 0002 does for the other actions, and keeps FFmpeg's `config_components.h` where
  the codec check finds it after the action's cleanup. Without the first part neither codecs nor DeckLink reach Linux.
  Avoid changing `release-options.cmake` for Linux for the same reason; if it must change, say so: it costs one cold
  Mac build.
- **NDI SDK for Linux:** NDI's public "latest 6.x" Linux SDK download, unpacked and its licence accepted
  non-interactively, with `NDI_SDK_ROOT` exported for the build; log the version it installed. Unpinned, like Windows
  (Rocky 9's glibc is not a floor problem the way macOS 11 is for the Macs).
- `check_output_plugins.py` gains a `linux` layout: plugins `plugins/Output/{NDI,BlackMagicDevices}.so`, NDI runtime
  `lib/libndi.so*`. Take the exact names from a real install tree, not from memory.
- **Package:** `OpenRV-<version>-linux-rocky9-x86_64.tar.gz`, one top folder `OpenRV-<version>/` like the Windows zip,
  keeping symlinks and executable bits.
- **Bundled system libraries** (studio's choice): any library RV needs that Rocky 9 ships only outside BaseOS and
  AppStream (EPEL, CRB) is copied into the package's `lib/`, where RV's own libraries already resolve; `libxcb-cursor`
  (Qt's X11 plugin) is the case found. Libraries that belong to the machine's graphics driver or display (`libGL`,
  `libEGL`, `libX11`, `libxcb`, ...) and glibc are never bundled.
  *Amended during the build:* OSMesa was first named here as the known case. The run gate showed a bundled OSMesa
  (from the build image's Mesa 25, with its LLVM) crashes `rvio_sw` on Rocky 9.0, whose own Mesa 22 OSMesa works.
  OSMesa must match the machine's Mesa, so it joins the never-bundled list; `rvio_sw` is optional, and the release
  notes say which package provides OSMesa on each 9.x.
- **Run gate**, job `linux-smoke`: a fresh **Rocky Linux 9.0** container (studio's choice: the oldest 9 release, so a
  pass covers every 9.x), with its repos pinned to the 9.0 vault so `dnf` doesn't pull newer libraries, and with
  EPEL and CRB off. It downloads `pkg-linux-x86_64`, installs the runtime package list the README documents (BaseOS
  and AppStream only: a workstation's X11/GL/audio libraries, nothing build-only), unpacks, and fails if `ldd` reports
  `not found` for any binary or library in the package, or if RV cannot start headless far enough to print its
  version. The package list it installs is the list the README and the release notes give artists.
- **Release notes and README:** a Linux row in the package table; "extract anywhere and run `bin/rv`"; "needs Rocky,
  Alma or RHEL 9 (x86_64)" plus the package list; DeckLink on Linux needs Blackmagic Desktop Video for Linux 15.0 or
  newer.

## Risks

- **Linux disk space.** The build relies on upstream's host-volume cleanup; the non-free codecs add little. A run
  that hits the disk limit shows up in the first build.
- **NDI on Linux** may want `avahi` for discovery on some networks; the studio's NDI hardware test covers it, and the
  README gets a line if it does.
- **Headless start check.** If RV can't print its version without a display even with Qt's offscreen platform, the
  gate falls back to `ldd` plus loading the plugins, and says so in the README.
- **Built on latest 9, tested on 9.0.** The build image is upstream's `rockylinux:9` (latest minor). If the 9.0 gate
  finds a symbol from a newer minor, building on an older 9 image is the fallback; that is new work, not a tweak.
- **Runner capacity.** Linux adds an `ubuntu-latest` job; the known shortage is on `macos-15` arm64, unchanged.

## Left to the builder

How `prepare` lists tags (`git ls-remote` or the API); the CLI shape of the new `release_meta.py` options; how 0007
keeps `config_components.h`; the exact NDI Linux download and installer flags; the runtime package list (found by the
run gate, kept minimal); script vs inline step for packaging, following `package_windows.py`.
