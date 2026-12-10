#!/usr/bin/env python3
"""Apply the studio's build-time patches to upstream files.

Patches live in .github/release/patches/*.patch and are applied in name order. They are
never committed as edits to upstream files. If any patch fails, the earlier ones are rolled
back and the job fails, naming the patch.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path


class PatchError(Exception):
    def __init__(self, name: str, stderr: str):
        super().__init__(f"Patch {name} does not apply: {stderr.strip()}")
        self.name = name
        self.stderr = stderr


def list_patches(patch_dir: Path) -> list[Path]:
    if not patch_dir.is_dir():
        raise FileNotFoundError(f"Patch directory {patch_dir} does not exist")
    return sorted(patch_dir.glob("*.patch"), key=lambda p: p.name)


def _git(repo_root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=repo_root, capture_output=True, text=True)


def _rollback(repo_root: Path) -> None:
    """Undo patches applied with --index, including files they added (and nothing else)."""
    added = _git(repo_root, "diff", "--cached", "--name-only", "--diff-filter=A", "-z").stdout
    _git(repo_root, "reset", "-q")
    _git(repo_root, "checkout", "--", ".")
    for rel in filter(None, added.split("\0")):
        (repo_root / rel).unlink(missing_ok=True)


def apply_patches(patch_dir: Path, repo_root: Path) -> list[str]:
    applied: list[str] = []
    for patch in list_patches(patch_dir):
        result = _git(repo_root, "apply", "--index", "--whitespace=nowarn", str(patch.resolve()))
        if result.returncode != 0:
            if applied:
                _rollback(repo_root)
            raise PatchError(patch.name, result.stderr)
        applied.append(patch.name)
    return applied


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("patch_dir", type=Path)
    parser.add_argument("--repo-root", type=Path, default=Path("."))
    args = parser.parse_args(argv)
    try:
        applied = apply_patches(args.patch_dir, args.repo_root)
    except (PatchError, FileNotFoundError) as e:
        print(f"::error::{e}")
        return 1
    if not applied:
        print("No build-time patches.")
    for name in applied:
        print(f"Applied: {name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
