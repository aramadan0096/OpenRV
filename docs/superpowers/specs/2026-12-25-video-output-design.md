# Release builds: Blackmagic DeckLink and NDI video output

Status: approved · 2026-12-25 · amended 2026-12-26: DeckLink SDK 15.0, not 14.1 (see Risks)

Extends [2026-12-10-release-builds-design.md](2026-12-10-release-builds-design.md). Every constraint there still
holds: upstream files change only through build-time patches, the fork is public, Macs are ad-hoc signed, and both
macOS packages must run on macOS 11 Big Sur.

## Intent

The studio sends RV's picture to other screens in three ways:

- a review-room monitor fed by a Blackmagic DeckLink card (calibrated SDI/HDMI display for dailies and client review);
- reference monitors at artists' desks;
- network viewing over NDI, to other screens and rooms.

Artists use all three package types (Windows, Apple Silicon Mac, Intel Big Sur Mac), so every package ships both
output plugins.

## Goals

- The `BlackMagicDevices` (DeckLink) and `NDI` output plugins are built and shipped in all three packages.
- A build fails when a plugin that should be in the package is missing, or when the macOS packages stop meeting the
  Big Sur floor because of the new libraries.
- NDI's trademark notice and a link to <https://ndi.video/> appear in the package README and the release notes.

## Non-goals

- Testing with real DeckLink cards or NDI receivers in CI. The studio checks output on real hardware.
- Shipping Blackmagic Desktop Video (the DeckLink driver). Artists who use DeckLink output install it; the README
  says so. The DeckLink API lives in that driver, so the plugin can't work without it.
- Changing upstream's plugin code.

## Anti-goals

- Either SDK committed to the public fork, or its download link printed in a log.
- An Intel package that no longer opens on Big Sur because of the NDI library.
- A release that silently lacks DeckLink because the download link broke.

## What exists

- Upstream builds `BlackMagicDevices` when `RV_DEPS_BMD_DECKLINK_SDK_ZIP_PATH` is set
  ([bmd.cmake](../../../cmake/dependencies/bmd.cmake)). That path is passed to ExternalProject as a URL or a file path,
  and the SDK version is read from `_<version>` in the file name. On Windows it runs `midl.exe` on `DeckLinkAPI.idl`.
  Blackmagic's zip `Blackmagic_DeckLink_SDK_15.0.zip` has one top-level folder holding `Win/include` and
  `Mac/include`. ExternalProject drops that top-level folder when it unpacks, which is the layout upstream expects.
- Upstream builds `NDI` when [FindNDI_SDK.cmake](../../../cmake/macros/FindNDI_SDK.cmake) finds the SDK at its default
  install path:
  - Windows: `%ProgramFiles%\NDI\NDI 6 SDK\{Include,Lib\x64,Bin\x64}`.
  - macOS: `/Library/NDI SDK for Apple/{include,lib/macOS}`.

  After the build it copies the NDI runtime library into the package: on Windows `Processing.NDI.Lib.x64.dll`, on
  macOS `libndi.dylib`.
- Patch 0002 passes `.github/release/release-options.cmake` to configure with `-C`. It already turns an environment
  variable into a CMake setting for ProRes (`RV_PRORES_SDK_ZIP` becomes `RV_DEPS_APPLE_PRORES_SDK_ZIP_PATH`). The macOS
  dependency cache key already includes that file.

## Approaches

1. **NDI from NDI's public download on every run; the DeckLink zip from a studio-hosted link kept in a secret.**
   Chosen. NDI's SDK installers are public. Blackmagic's download sits behind a sign-up form, and its signed links
   expire after about three hours.
2. **Both SDKs from studio-hosted links.** Pinned versions, but more upkeep, and NDI updates have to be done by hand.
   Not chosen.
3. **Copy the DeckLink headers into the fork.** Dropped. Current DeckLink headers defer to Blackmagic's EULA rather than
   granting a free license, which rules them out for a public fork.

Hosting for the DeckLink zip: the user chose a Dropbox shared link. The other option was a private GitHub repo with a
read-only token.

## Design

### DeckLink

- **Secret.** `DECKLINK_SDK_URL` holds the studio Dropbox link to `Blackmagic_DeckLink_SDK_15.0.zip`, with `dl=1` so
  Dropbox serves the file instead of a preview page. Only the fetch step sees it, under the same rule and test as
  `PRORES_SDK_URL`.
- **Fetch step.** Runs in all three build jobs, before "Build OpenRV".
  - Downloads to `$RUNNER_TEMP/decklink-sdk/Blackmagic_DeckLink_SDK_<version>.zip`.
  - `<version>` comes from the repo variable `DECKLINK_SDK_VERSION` (default `15.0`) and must match
    `^[0-9]+\.[0-9]+(\.[0-9]+)?$`.
  - The file's SHA-256 must equal the repo variable `DECKLINK_SDK_SHA256` (default
    `4617f0db634e5ef3ee24a6ade03616e15c837d19f3a9a1e220dc34a7916a2673`, the 15.0 zip first fetched on 2026-12-26). A wrong hash,
    an HTML page or a failed download stops the build with an error.
  - Exports `RV_DECKLINK_SDK_ZIP` for configure.
- **No secret set.** A `::notice::` is printed and the build goes on without DeckLink, as ProRes does. The plugin check
  then doesn't require DeckLink. When the secret is set but the download fails, the build fails, so a release never
  silently lacks DeckLink.
- **`release-options.cmake`.** When `RV_DECKLINK_SDK_ZIP` is set, it sets `RV_DEPS_BMD_DECKLINK_SDK_ZIP_PATH`.
- **Windows `midl.exe`.** `ilammy/msvc-dev-cmd` normally puts the Windows SDK's `bin` folder on `PATH`. The first
  run confirms it. If it doesn't, a build-time patch fixes it.

### NDI

- **Windows.** Download `https://downloads.ndi.tv/SDK/NDI_SDK/NDI%206%20SDK.exe` and run it silently to its default
  folder, which is the folder FindNDI_SDK searches.
- **macOS: NDI 5.6.1, not 6.** Checked on 2026-12-25 by unpacking both Apple SDK pkgs and reading the `libndi.dylib`
  load commands:

  | SDK pkg | NDI | `libndi.dylib` minimum macOS |
  |---|---|---|
  | `Install_NDI_SDK_v6_Apple.pkg` | 6.4.0.2 | 13.0 (x86_64 and arm64) |
  | `Install_NDI_SDK_v5_Apple.pkg` | 5.6.1 | 10.12 (x86_64), 11.0 (arm64) |

  NDI 6 would break the Big Sur floor for both Mac packages, so the Macs use NDI 5.6.1. All 18 NDI functions RV's
  plugin uses exist in the 5.6.1 headers. NDI 6 receivers on the network accept NDI 5 senders.
  - The step downloads `https://downloads.ndi.tv/SDK/NDI_SDK_Mac/Install_NDI_SDK_v5_Apple.pkg` (419 MB, last changed
    2024-02-20).
  - It checks SHA-256 `cf252cad19e4e0477f3a7a1ad23282218559d9e9dc6734f18d50b998b9b15ba8` and fails on a mismatch.
  - It runs `sudo installer -pkg <file> -target /`, which installs to `/Library/NDI SDK for Apple/`, the folder
    FindNDI_SDK searches.
- **Windows stays on NDI 6.** Windows has no OS floor issue. Its link always serves the latest 6.x SDK (6.4.0.2,
  checked 2026-12-25), so the Windows step logs the installed version instead of pinning a hash. That way a change in
  behaviour can be traced to an NDI update. The installer is Inno Setup 6.1 (`/VERYSILENT /SUPPRESSMSGBOXES
  /NORESTART /SP-`).
- **No cache.** The Mac pkg is 419 MB, but GitHub's runners download it quickly, and a cached copy would compete with
  the macOS dependency caches for the 10 GB cache limit.

### Check after the build

A new check runs next to "Check FFmpeg codecs". It fails the job unless the build stage contains:

- the `NDI` output plugin and the NDI runtime library, always;
- the `BlackMagicDevices` output plugin, whenever the DeckLink zip was fetched.

On macOS the check also reads the minimum macOS of the staged `libndi.dylib` and fails above `MACOS_MIN_VERSION`
(11.0). This runs on every build, because the library is prebuilt and doesn't depend on stage 2. Decision recorded as
my call, after the builder check: the existing verify gate (`verify_macos.py`) only reports while
`BIGSUR_FLOOR: 'false'`. It starts covering the plugins themselves when stage 2 turns the floor on. This work lands
before stage 2, because the studio asked for it now. Each of the two changes forces one cold macOS rebuild.

### Keeping the SDK out of the public cache

My call, after the builder check: the macOS dependency cache saves `./_build/RV_DEPS_*`. That would copy the unpacked
DeckLink SDK (`_build/RV_DEPS_BMD`) into the Actions cache of a public repo, where workflows from fork pull requests can
restore it. The zip itself is a local-path URL that ExternalProject extracts in place, so no copy lands in
`RV_DEPS_DOWNLOAD`. A build-time patch therefore excludes `_build/RV_DEPS_BMD`, and Apple's ProRes SDK
(`_build/RV_DEPS_APPLE`), from the cache paths in the macOS action, on restore and on save.

Amended after the final review (2026-12-25): actions/cache globs without implicit descendants, so a `!` line only
removes a folder that an include line yields itself, and exclusions inside the cached `_build/cmake/dependencies` would
do nothing. ExternalProject's done-stamps live there (`<name>-prefix`), and a cached stamp without the cached sources
would skip unpacking. The patch therefore deletes both SDKs' `-prefix` folders in a step just before the cache is
saved. Fetching and unpacking the zip again on each run costs seconds.

### Docs and notices

- The release README gets a "Video output" section:
  - what each plugin needs on an artist's machine (Blackmagic Desktop Video for DeckLink; nothing for NDI);
  - how to update the DeckLink SDK: upload the new zip, update the secret, and set `DECKLINK_SDK_VERSION` and
    `DECKLINK_SDK_SHA256`.
- The operator guide (`.github/release/README.md`) and the GitHub Release notes, which is where artists download
  from, carry "NDI® is a registered trademark of Vizrt NDI AB." and <https://ndi.video/>. No new file goes inside the
  zip or dmg (my call).

### Cache

The macOS dependency cache key hashes `release-options.cmake`, so changing that file forces one cold macOS rebuild:
about 1 h 15 min on arm64 and 4 h 15 min on Intel. This is expected.

## Left to the builder

- Whether to make `fetch-prores-sdk.sh` generic or add a second script. The preference is reuse, as long as the existing
  ProRes tests keep passing.
- The exact staged paths of the output plugins, which the plugin check looks for.
- How to read the installed NDI version.

## Risks

- DeckLink on Windows depends on `midl.exe`, and upstream CI doesn't exercise that path.
- **SDK version.** Upstream's plugin needs DeckLink SDK 15.0 (commit 48b42f01 moved it to the 14.3 API), although
  its build guide still names 14.1. Run 51705006277 failed to compile against 14.1 on Windows and Intel macOS
  (`IDeckLinkVideoBuffer` undeclared), so the pin moved to 15.0 on 2026-12-26. DeckLink machines need Desktop
  Video 15.0 or newer, the safe floor for an app built with that SDK.
- **DeckLink on Big Sur Macs.** The user decided (2026-12-25) that no Big Sur Mac drives a DeckLink card; only
  Windows or newer macOS machines do. So one SDK 15.0 zip serves all three builds. Big Sur Macs still get the plugin,
  and without a working driver it finds no card. The package must still open there, which the Big Sur hardware test
  covers.
- NDI's Windows link serves "latest". A new NDI release can change the Windows build with no change in this repo.
- The Macs ship NDI 5.6.1, which NDI no longer updates.
- A Dropbox link can be revoked or rate-limited. With the secret set, the build then fails loudly.
- Neither plugin can be exercised in CI, so hardware acceptance stays manual.
