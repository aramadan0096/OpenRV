#!/usr/bin/env python3
"""Package the Linux install tree as OpenRV-<version>-linux-rocky9-x86_64.tar.gz.

Copies the system libraries named in linux-bundled-libs.txt into lib/ first: those Rocky 9 ships
only outside BaseOS and AppStream (EPEL, CRB), which managed machines may not be able to enable.
Graphics driver, display and C runtime libraries are never bundled: they must come from the
machine itself.
"""
from __future__ import annotations

import argparse
import shutil
import sys
import tarfile
from pathlib import Path

# Library names (the part before ".so") that belong to the machine, never to the package.
NEVER_BUNDLE = {
    "libc", "libm", "libdl", "libpthread", "librt",
    "libGL", "libGLX", "libGLdispatch", "libEGL", "libX11", "libxcb", "libdrm", "libgbm",
    # Must match the machine's Mesa: the build image's newer OSMesa crashed rvio_sw on Rocky 9.0.
    "libOSMesa",
}
NEVER_BUNDLE_PREFIXES = ("ld-linux", "libGLX_", "libEGL_", "libLLVM")


def read_list(path: Path) -> list[str]:
    names = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            names.append(line)
    return names


def _never_bundle(soname: str) -> bool:
    base = soname.split(".so", 1)[0]
    return base in NEVER_BUNDLE or soname.startswith(NEVER_BUNDLE_PREFIXES)


def bundle_libs(install_dir: Path, sonames: list[str], search_dirs: list[Path]) -> list[str]:
    refused = [s for s in sonames if _never_bundle(s)]
    if refused:
        raise ValueError(f"Never bundle driver, display or C runtime libraries: {', '.join(refused)}")
    copied = []
    for soname in sonames:
        src = next((d / soname for d in search_dirs if (d / soname).exists()), None)
        if src is None:
            raise ValueError(f"{soname} not found in {', '.join(str(d) for d in search_dirs)}")
        dest = install_dir / "lib" / soname
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src.resolve(), dest)
        copied.append(soname)
    return copied


def make_tarball(install_dir: Path, version: str, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    top = f"OpenRV-{version}"
    dest = out_dir / f"{top}-linux-rocky9-x86_64.tar.gz"
    with tarfile.open(dest, "w:gz") as tf:
        tf.add(install_dir, arcname=top, recursive=True)  # keeps symlinks and modes
    return dest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--install-dir", required=True, type=Path)
    parser.add_argument("--version", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--bundle-list", required=True, type=Path)
    parser.add_argument("--search-dir", type=Path, action="append",
                        help="where to find bundled libraries (repeatable; default /usr/lib64)")
    args = parser.parse_args(argv)
    if not args.install_dir.is_dir():
        print(f"::error::Install directory {args.install_dir} not found")
        return 1
    try:
        for name in bundle_libs(args.install_dir, read_list(args.bundle_list),
                                args.search_dir or [Path("/usr/lib64")]):
            print(f"Bundled {name}")
    except ValueError as e:
        print(f"::error::{e}")
        return 1
    print(make_tarball(args.install_dir, args.version, args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
