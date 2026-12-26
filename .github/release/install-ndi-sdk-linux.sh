#!/usr/bin/env bash
# Installs NDI's SDK for Linux and exports NDI_SDK_ROOT, where upstream's FindNDI_SDK.cmake looks
# (include/ and lib/x86_64-linux-gnu/), so the NDI output plugin is built and libndi is packaged.
#
# Usage: install-ndi-sdk-linux.sh <dest-dir>
# Env:   NDI_SDK_LINUX_URL  optional; defaults to NDI's public "latest 6.x" Linux SDK (not pinned,
#                           like Windows; the installed version is logged).
#        GITHUB_ENV         set by GitHub Actions.
set -euo pipefail

dest=${1:?usage: install-ndi-sdk-linux.sh <dest-dir>}
url=${NDI_SDK_LINUX_URL:-https://downloads.ndi.tv/SDK/NDI_SDK_Linux/Install_NDI_SDK_v6_Linux.tar.gz}

mkdir -p "$dest"
cd "$dest"
if ! curl -fsSL --retry 5 --retry-delay 5 --retry-all-errors -o ndi-sdk.tar.gz "$url"; then
  echo "::error::Could not download the NDI SDK for Linux from $url"
  exit 1
fi
tar -xzf ndi-sdk.tar.gz
installer=$(find . -maxdepth 1 -name 'Install_NDI_SDK_*_Linux.sh' | head -n 1)
if [ -z "$installer" ]; then
  echo "::error::No Install_NDI_SDK_*_Linux.sh in the NDI download"
  exit 1
fi
# The installer pages its licence and unpacks only after reading "y". By downloading it we accept
# NDI's licence for the studio build; the release notes carry NDI's trademark notice.
export PAGER=cat
(yes y 2>/dev/null || true) | bash "$installer" >/dev/null

header=$(find "$PWD" -name Processing.NDI.Lib.h -path '*/include/*' | head -n 1)
if [ -z "$header" ]; then
  echo "::error::The NDI installer did not unpack include/Processing.NDI.Lib.h under $dest"
  exit 1
fi
root=$(dirname "$(dirname "$header")")
lib=$(find "$root/lib/x86_64-linux-gnu" -maxdepth 1 -name 'libndi.so.*.*' 2>/dev/null | sort | tail -n 1)
if [ -z "$lib" ]; then
  echo "::error::No libndi.so.<version> under $root/lib/x86_64-linux-gnu"
  exit 1
fi
echo "NDI SDK for Linux ${lib##*/libndi.so.} in $root"
echo "NDI_SDK_ROOT=$root" >> "$GITHUB_ENV"
