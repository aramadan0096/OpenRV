#!/usr/bin/env bash
# Downloads Blackmagic's DeckLink SDK zip and exports its path as RV_DECKLINK_SDK_ZIP
# (read by release-options.cmake, which turns on upstream's BlackMagicDevices output plugin).
#
# Usage: fetch-decklink-sdk.sh <dest-dir>
# Env:   DECKLINK_SDK_URL     repository secret; a direct download link to the SDK zip
#                             (a Dropbox link needs dl=1). Empty: skip, except on release builds.
#        DECKLINK_SDK_VERSION optional repository variable, e.g. 15.0 (default). Upstream's plugin needs
#                             15.0 or newer (commit 48b42f01); its build guide still names 14.1.
#        DECKLINK_SDK_SHA256  optional repository variable; SHA-256 of the zip (default: the 15.0 zip).
#        RELEASE_BUILD        "true" when this run publishes a release (prepare's publish output).
#        GITHUB_ENV           set by GitHub Actions.
#
# The SDK must never be committed: this fork is public. Never echo the URL.
set -euo pipefail

dest=${1:?usage: fetch-decklink-sdk.sh <dest-dir>}

if [ -z "${DECKLINK_SDK_URL:-}" ]; then
  if [ "${RELEASE_BUILD:-}" = "true" ]; then
    echo "::error::DECKLINK_SDK_URL secret not set: a release build must include DeckLink output"
    exit 1
  fi
  echo "::notice::DECKLINK_SDK_URL secret not set: building without the DeckLink output plugin"
  exit 0
fi

version=${DECKLINK_SDK_VERSION:-15.0}
expected=${DECKLINK_SDK_SHA256:-4617f0db634e5ef3ee24a6ade03616e15c837d19f3a9a1e220dc34a7916a2673}
# bmd.cmake reads the version from the file name with ".*_([0-9]+\.[0-9]+(\.[0-9]+)?).*".
if ! [[ $version =~ ^[0-9]+\.[0-9]+(\.[0-9]+)?$ ]]; then
  echo "::error::DECKLINK_SDK_VERSION must look like 15.0 or 15.0.1"
  exit 1
fi

mkdir -p "$dest"
zip="$dest/Blackmagic_DeckLink_SDK_$version.zip"
if ! curl -fsSL --retry 5 --retry-delay 5 --retry-all-errors -o "$zip" "$DECKLINK_SDK_URL" 2>/dev/null; then
  rm -f "$zip"
  echo "::error::Could not download the DeckLink SDK from DECKLINK_SDK_URL"
  exit 1
fi

# A share link without dl=1, or an expired one, returns an HTML page, not the zip.
if [ "$(head -c 2 "$zip")" != "PK" ]; then
  rm -f "$zip"
  echo "::error::DECKLINK_SDK_URL did not return a zip file; it must be a direct download link (Dropbox: dl=1)"
  exit 1
fi

# Hash from stdin: GNU sha256sum prefixes the hash with "\" when the file name has a backslash
# (RUNNER_TEMP on Windows is D:\a\_temp).
if command -v sha256sum >/dev/null 2>&1; then
  actual=$(sha256sum < "$zip" | cut -d' ' -f1)
else
  actual=$(shasum -a 256 < "$zip" | cut -d' ' -f1)
fi
if [ "$actual" != "$expected" ]; then
  rm -f "$zip"
  echo "::error::DeckLink SDK SHA-256 is $actual, expected $expected. For a new SDK, set the DECKLINK_SDK_SHA256 and DECKLINK_SDK_VERSION repository variables."
  exit 1
fi

if command -v cygpath >/dev/null 2>&1; then
  zip=$(cygpath -m "$zip")
fi
echo "RV_DECKLINK_SDK_ZIP=$zip" >> "$GITHUB_ENV"
echo "Blackmagic DeckLink SDK $version downloaded (SHA-256 $actual)"
