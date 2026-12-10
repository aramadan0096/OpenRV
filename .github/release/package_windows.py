#!/usr/bin/env python3
"""Package the Windows install tree as OpenRV-<version>-windows-x86_64.zip.

Bundles the MSVC runtime DLLs next to rv.exe when they are missing, so artists don't need
the VC++ redistributable installed.
"""
from __future__ import annotations

import argparse
import shutil
import sys
import zipfile
from pathlib import Path

CRT_DLLS = (
    "vcruntime140.dll", "vcruntime140_1.dll", "msvcp140.dll",
    "msvcp140_1.dll", "msvcp140_2.dll", "concrt140.dll",
)
_CORE_DLLS = ("vcruntime140.dll", "msvcp140.dll")
_WARNING = "::warning::VC++ runtime not bundled; artists need the VC++ 2015-2022 x64 redistributable"


def ensure_crt(bin_dir: Path, crt_root: Path | None) -> list[str]:
    missing = [n for n in CRT_DLLS if not (bin_dir / n).exists()]
    if not missing:
        return []
    crt_dirs = sorted((crt_root / "x64").glob("Microsoft.VC14*.CRT"), reverse=True) if crt_root else []
    if not crt_dirs:
        if any(n in missing for n in _CORE_DLLS):
            print(_WARNING)
        return []
    copied = []
    for name in missing:
        src = next((d / name for d in crt_dirs if (d / name).is_file()), None)
        if src is not None:
            shutil.copy2(src, bin_dir / name)
            copied.append(name)
    return copied


def make_zip(install_dir: Path, version: str, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    top = f"OpenRV-{version}"
    dest = out_dir / f"{top}-windows-x86_64.zip"
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(install_dir.rglob("*")):
            if p.is_file():
                zf.write(p, f"{top}/{p.relative_to(install_dir).as_posix()}")
    return dest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install-dir", required=True, type=Path)
    parser.add_argument("--version", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--crt-root", type=Path, default=None)
    args = parser.parse_args(argv)
    if not args.install_dir.is_dir():
        print(f"::error::Install directory {args.install_dir} not found")
        return 1
    crt_root = args.crt_root if args.crt_root and str(args.crt_root).strip() else None
    for name in ensure_crt(args.install_dir / "bin", crt_root):
        print(f"Bundled {name}")
    print(make_zip(args.install_dir, args.version, args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
