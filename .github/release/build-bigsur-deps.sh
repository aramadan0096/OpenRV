#!/usr/bin/env bash
# Build static xz (liblzma), readline and Tcl/Tk for macOS $MACOSX_DEPLOYMENT_TARGET into <prefix>.
#
# OpenRV's Python build links these from Homebrew, whose bottles target the runner's macOS.
# Static archives built here are embedded into Python's _lzma, readline and _tkinter modules,
# so nothing extra is bundled into RV.app. Tcl/Tk script libraries are not shipped: tkinter
# only has to import (spec: Non-goals).
#
# Versions and checksums match Homebrew's xz, readline and tcl-tk@8 formulae as of 2026-12-10
# (formulae.brew.sh API and homebrew-core Formula/t/tcl-tk@8.rb).
#
# Usage: MACOSX_DEPLOYMENT_TARGET=11.0 build-bigsur-deps.sh <prefix>
set -euo pipefail

XZ_VERSION="5.8.5"
XZ_SHA256="7393bd41ebac79c9817547f27b599a55db5574978f5902453f5a9e6665fec789"
READLINE_VERSION="8.3"
READLINE_SHA256="fe5383204467828cd495ee8d1d3c037a7eba1389c22bc6a041f627976f9061cc"
# Official upstream bugfix patches readline83-001..006 (strip p0), as Homebrew applies them.
READLINE_PATCHES=(
  "001 21f0a03106dbe697337cd25c70eb0edbaa2bdb6d595b45f83285cdd35bac84de"
  "002 e27364396ba9f6debf7cbaaf1a669e2b2854241ae07f7eca74ca8a8ba0c97472"
  "003 72dee13601ce38f6746eb15239999a7c56f8e1ff5eb1ec8153a1f213e4acdb29"
  "004 1f189c4566aa35950964647b9ec3be1a821e42b86048129c63eb7f9d4d2f5a74"
  "005 5481adbe161c9f6ba972c74db9e18c7aa351d3df3035cc4a673a1aa06247d1c6"
  "006 4ebd261a608287796e171af0ea9af5a1e3122e46672accda2484b6698c47c1a4"
)
TCLTK_VERSION="8.6.18"
TCL_SHA256="14f9af32b1767ff718477a8f974ad03c34341097e6b43f4ce54644ee974e268e"
TK_SHA256="95cd528a80f5e4bdb557af9b14a7197d6860793a3894e25e7c9fad2ed05d4c3c"

if [[ $# -ne 1 ]]; then
  echo "usage: MACOSX_DEPLOYMENT_TARGET=11.0 $0 <prefix>" >&2
  exit 2
fi
if [[ -z "${MACOSX_DEPLOYMENT_TARGET:-}" ]]; then
  echo "::error::MACOSX_DEPLOYMENT_TARGET must be set" >&2
  exit 1
fi

prefix="$1"
script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
mkdir -p "$prefix"
prefix="$(cd "$prefix" && pwd)"
jobs="$(sysctl -n hw.ncpu)"

export CFLAGS="-mmacosx-version-min=${MACOSX_DEPLOYMENT_TARGET} -O2"
export LDFLAGS="-mmacosx-version-min=${MACOSX_DEPLOYMENT_TARGET}"
export PKG_CONFIG_PATH="$prefix/lib/pkgconfig"

fetch() { # fetch <url> <sha256> <dest>
  curl -fsSL --retry 5 --retry-delay 5 --retry-all-errors -o "$3" "$1"
  echo "$2  $3" | shasum -a 256 -c -
}

# --- xz ---------------------------------------------------------------------------------
fetch "https://github.com/tukaani-project/xz/releases/download/v${XZ_VERSION}/xz-${XZ_VERSION}.tar.gz" \
  "$XZ_SHA256" "$work/xz.tar.gz"
tar -xzf "$work/xz.tar.gz" -C "$work"
(
  cd "$work/xz-${XZ_VERSION}"
  ./configure --prefix="$prefix" --disable-shared --enable-static --disable-doc --disable-nls \
    --disable-xz --disable-xzdec --disable-lzmadec --disable-lzmainfo --disable-scripts
  make -j"$jobs"
  make install
)

# --- readline ---------------------------------------------------------------------------
fetch "https://ftpmirror.gnu.org/readline/readline-${READLINE_VERSION}.tar.gz" \
  "$READLINE_SHA256" "$work/readline.tar.gz"
tar -xzf "$work/readline.tar.gz" -C "$work"
for entry in "${READLINE_PATCHES[@]}"; do
  read -r num sha <<<"$entry"
  fetch "https://ftpmirror.gnu.org/readline/readline-${READLINE_VERSION}-patches/readline83-${num}" \
    "$sha" "$work/readline83-${num}"
  (cd "$work/readline-${READLINE_VERSION}" && patch -p0 <"$work/readline83-${num}")
done
(
  cd "$work/readline-${READLINE_VERSION}"
  # Static only; links against the SDK's ncurses (/usr/lib), which is allowed.
  ./configure --prefix="$prefix" --disable-shared --enable-static --with-curses
  make -j"$jobs"
  make install
)

# --- Tcl/Tk -----------------------------------------------------------------------------
fetch "https://downloads.sourceforge.net/project/tcl/Tcl/${TCLTK_VERSION}/tcl${TCLTK_VERSION}-src.tar.gz" \
  "$TCL_SHA256" "$work/tcl.tar.gz"
fetch "https://downloads.sourceforge.net/project/tcl/Tcl/${TCLTK_VERSION}/tk${TCLTK_VERSION}-src.tar.gz" \
  "$TK_SHA256" "$work/tk.tar.gz"
tar -xzf "$work/tcl.tar.gz" -C "$work"
tar -xzf "$work/tk.tar.gz" -C "$work"
(
  cd "$work/tcl${TCLTK_VERSION}/unix"
  ./configure --prefix="$prefix" --disable-shared --enable-threads --enable-64bit
  make -j"$jobs"
  make install
)
(
  cd "$work/tk${TCLTK_VERSION}/unix"
  ./configure --prefix="$prefix" --disable-shared --enable-threads --enable-64bit \
    --enable-aqua=yes --without-x --with-tcl="$prefix/lib"
  make -j"$jobs"
  make install
)

# Static linking needs the private link flags public: fold Libs.private, plus the libraries
# Tcl and Tk report in their *Config.sh, into Libs. "-framework X" becomes "-Wl,-framework,X"
# so pkg-config can't merge the repeated "-framework" tokens.
# shellcheck disable=SC1091,SC2153 # TCL_LIBS comes from the generated tclConfig.sh
tcl_libs="$(. "$prefix/lib/tclConfig.sh" && echo "$TCL_LIBS")"
# shellcheck disable=SC1091,SC2153 # TK_LIBS comes from the generated tkConfig.sh
tk_libs="$(. "$prefix/lib/tkConfig.sh" && echo "$TK_LIBS")"
for pc in "$prefix/lib/pkgconfig/tcl.pc:$tcl_libs" "$prefix/lib/pkgconfig/tk.pc:$tk_libs"; do
  python3 - "${pc%%:*}" "${pc#*:}" <<'PY'
import re, sys
path, config_libs = sys.argv[1], sys.argv[2]
text = open(path).read()
# [ \t]*, not \s*: an empty Libs.private must not swallow the next line.
private = re.search(r"^Libs\.private:[ \t]*(.*)$", text, re.M)
extra = (private.group(1) if private else "") + " " + config_libs
extra = re.sub(r"-(weak_)?framework\s+(\S+)", r"-Wl,-\1framework,\2", extra).strip()
if extra:
    text = re.sub(r"^(Libs:.*)$", lambda m: m.group(1) + " " + extra, text, count=1, flags=re.M)
open(path, "w").write(text)
PY
done

# --- self-check -------------------------------------------------------------------------
shopt -s nullglob
dylibs=("$prefix"/lib/*.dylib)
if (( ${#dylibs[@]} )); then
  echo "::error::shared libraries found in $prefix/lib: ${dylibs[*]}" >&2
  exit 1
fi
for lib in liblzma.a libreadline.a libhistory.a libtcl8.6.a libtk8.6.a; do
  [[ -f "$prefix/lib/$lib" ]] || { echo "::error::missing $prefix/lib/$lib" >&2; exit 1; }
done
objs="$work/objs"
for archive in "$prefix"/lib/*.a; do
  rm -rf "$objs" && mkdir -p "$objs"
  (cd "$objs" && ar -x "$archive")
  for obj in "$objs"/*.o; do
    otool -l "$obj" >"$objs/otool.txt"
    python3 - "$script_dir" "$objs/otool.txt" "$MACOSX_DEPLOYMENT_TARGET" "$archive" "$(basename "$obj")" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
from verify_macos import parse_otool_l, version_tuple
info = parse_otool_l(open(sys.argv[2]).read())
bad = [v for v in info.minos if version_tuple(v) > version_tuple(sys.argv[3])]
if bad:
    print(f"::error::{sys.argv[4]}({sys.argv[5]}) requires macOS {bad[0]}", file=sys.stderr)
    sys.exit(1)
PY
  done
done
# CPython's configure links this silently and drops _tkinter if it fails; fail here with the error.
tk_cflags="$(pkg-config --cflags tcl tk)"
tk_ldlibs="$(pkg-config --libs tcl tk)"
echo "tcl/tk cflags: $tk_cflags"
echo "tcl/tk libs:   $tk_ldlibs"
cat >"$work/tkcheck.c" <<'C'
#include <tcl.h>
#include <tk.h>
int main(void) { void *a = (void *)Tcl_Init; void *b = (void *)Tk_Init; return a == b; }
C
# shellcheck disable=SC2086 # pkg-config output is a word list
if ! cc $CFLAGS $tk_cflags "$work/tkcheck.c" -o "$work/tkcheck" $tk_ldlibs $LDFLAGS; then
  echo "::error::a static Tcl/Tk link test failed, so CPython would build without _tkinter" >&2
  exit 1
fi
echo "Big Sur deps OK in $prefix (deployment target $MACOSX_DEPLOYMENT_TARGET)"
