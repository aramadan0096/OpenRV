#!/usr/bin/env bash
# Downloads Apple's ProRes SDK zip for the Windows build and exports its path as RV_PRORES_SDK_ZIP
# (read by release-options.cmake).
#
# Usage: fetch-prores-sdk.sh <dest-dir>
# Env:   PRORES_SDK_URL      repository secret; a direct download link to the SDK zip. Empty: skip.
#        PRORES_SDK_VERSION  optional repository variable, e.g. 15B54 (letters/digits only).
#        GITHUB_ENV          set by GitHub Actions.
#
# The SDK must never be committed: this fork is public. Never echo the URL.
set -euo pipefail

dest=${1:?usage: fetch-prores-sdk.sh <dest-dir>}

if [ -z "${PRORES_SDK_URL:-}" ]; then
  echo "::notice::PRORES_SDK_URL secret not set: building without Apple's ProRes SDK (FFmpeg's ProRes decoder is used)"
  exit 0
fi

version=${PRORES_SDK_VERSION:-SDK}
# prores.cmake reads the version from the file name with ".*[-_]([0-9A-Z]+)\.zip".
if ! [[ $version =~ ^[0-9A-Z]+$ ]]; then
  echo "::error::PRORES_SDK_VERSION must be capital letters and digits only (e.g. 15B54)"
  exit 1
fi

mkdir -p "$dest"
zip="$dest/ProResDecoder-$version.zip"
if ! curl -fsSL --retry 5 --retry-delay 5 --retry-all-errors -o "$zip" "$PRORES_SDK_URL"; then
  rm -f "$zip"
  echo "::error::Could not download the ProRes SDK from PRORES_SDK_URL"
  exit 1
fi

# A share link that needs a sign-in returns an HTML page, not the zip.
if [ "$(head -c 2 "$zip")" != "PK" ]; then
  rm -f "$zip"
  echo "::error::PRORES_SDK_URL did not return a zip file; it must be a direct download link"
  exit 1
fi

if command -v cygpath >/dev/null 2>&1; then
  zip=$(cygpath -m "$zip")
fi
echo "RV_PRORES_SDK_ZIP=$zip" >> "$GITHUB_ENV"
echo "Apple ProRes SDK $version downloaded"
