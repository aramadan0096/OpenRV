#!/usr/bin/env python3
"""Run gate for the Linux package, on a bare Rocky Linux 9.0 with only the documented packages.

Unpacks the tarball, then fails if `ldd` reports a missing library or a too-old symbol version
(GLIBC_x) for any ELF file in it (with the LD_LIBRARY_PATH bin/rv sets), or if bin/rv cannot start
headless and print its version. A missing soname the package itself ships counts as resolved (the
process loads it first, e.g. libshiboken6 for PySide6). --ignore-list names optional files (Qt
plugins RV never loads, unused SDK libraries) whose missing sonames only warn.

Usage: smoke_linux.py --tarball OpenRV-<version>-linux-rocky9-x86_64.tar.gz --work DIR [--ignore-list FILE]
Exit: 0 package runs; 1 something missing or RV failed to start.
"""
from __future__ import annotations

import argparse
import fnmatch
import os
import re
import subprocess
import sys
import tarfile
from pathlib import Path

_NOT_FOUND = re.compile(r"^\s*(\S+) => not found", re.M)
_VERSION = re.compile(r"(\S+: version `[^']+' not found \(required by [^)]+\))")


def ldd_missing(ldd_output: str) -> list[str]:
    return _NOT_FOUND.findall(ldd_output)


def ldd_version_errors(ldd_output: str) -> list[str]:
    return _VERSION.findall(ldd_output)


def read_ignores(path: Path) -> list[tuple[str, frozenset[str]]]:
    """Lines of `<glob of the needing file> <soname>...`; # starts a comment."""
    ignores = []
    for line in path.read_text(encoding="utf-8").splitlines():
        words = line.split("#", 1)[0].split()
        if not words:
            continue
        if len(words) < 2:
            raise ValueError(f"{path.name}: '{line.strip()}' names no soname to ignore")
        ignores.append((words[0], frozenset(words[1:])))
    return ignores


def classify(missing: dict[str, list[str]], shipped: set[str],
             ignores: list[tuple[str, frozenset[str]]]) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """Splits soname -> needing files into (errors, warnings)."""
    errors: dict[str, list[str]] = {}
    warnings: dict[str, list[str]] = {}
    for soname, users in missing.items():
        if soname in shipped:
            continue
        for user in users:
            ignored = any(soname in names and fnmatch.fnmatchcase(user, glob) for glob, names in ignores)
            (warnings if ignored else errors).setdefault(soname, []).append(user)
    return errors, warnings


def _users(users: list[str]) -> str:
    return f"{', '.join(users[:3])}{' ...' if len(users) > 3 else ''}"


def _elf_files(root: Path) -> list[Path]:
    files = []
    for p in sorted(root.rglob("*")):
        if p.is_file() and not p.is_symlink():
            with open(p, "rb") as f:
                if f.read(4) == b"\x7fELF":
                    files.append(p)
    return files


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tarball", required=True, type=Path)
    ap.add_argument("--work", required=True, type=Path)
    ap.add_argument("--ignore-list", type=Path, help="optional files whose missing sonames only warn")
    args = ap.parse_args(argv)

    args.work.mkdir(parents=True, exist_ok=True)
    with tarfile.open(args.tarball) as tf:
        tf.extractall(args.work)
    tops = [p for p in args.work.iterdir() if p.is_dir()]
    if len(tops) != 1:
        print(f"::error::Expected one top folder in {args.tarball.name}, found {[p.name for p in tops]}")
        return 1
    top = tops[0]
    # bin/rv (tcsh) puts lib/ (and sometimes lib/OpenSSL) on LD_LIBRARY_PATH before starting rv.bin.
    env = {**os.environ, "LD_LIBRARY_PATH": f"{top / 'lib'}:{top / 'lib/OpenSSL'}", "QT_QPA_PLATFORM": "offscreen"}

    errors = []
    missing: dict[str, list[str]] = {}
    elves = _elf_files(top)
    for elf in elves:
        res = subprocess.run(["ldd", str(elf)], env=env, capture_output=True, text=True)
        for soname in ldd_missing(res.stdout):
            missing.setdefault(soname, []).append(str(elf.relative_to(top)))
        errors += ldd_version_errors(res.stdout + res.stderr)
    shipped = {p.name for p in top.rglob("*")}
    missing_errors, warnings = classify(missing, shipped, read_ignores(args.ignore_list) if args.ignore_list else [])
    for soname, users in sorted(warnings.items()):
        print(f"::warning::{soname} not found, optional (needed by {_users(users)})")
    for soname, users in sorted(missing_errors.items()):
        errors.append(f"{soname} not found (needed by {_users(users)})")

    try:
        run = subprocess.run([str(top / "bin/rv"), "-version"], env=env, capture_output=True, text=True,
                             timeout=120)
        print(run.stdout + run.stderr)
        if run.returncode != 0:
            errors.append(f"bin/rv -version exited {run.returncode}")
    except (OSError, subprocess.TimeoutExpired) as e:
        errors.append(f"bin/rv -version did not run: {e}")

    for e in errors:
        print(f"::error::{e}")
    if errors:
        return 1
    print(f"Linux package OK: {len(elves)} ELF files resolve, bin/rv starts headless.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
