"""Applies the real build-time patches to copies of the upstream files they touch.

Runs in the workflow's prepare job, so a patch that no longer applies after an upstream
rebase fails in minutes instead of hours into a build.
"""
import re
import shutil
import subprocess
from pathlib import Path

from apply_patches import apply_patches, list_patches

ROOT = Path(__file__).resolve().parents[3]
PATCH_DIR = ROOT / ".github/release/patches"


def _patched_tree(tmp_path: Path) -> Path:
    tree = tmp_path / "tree"
    tree.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=tree, check=True)
    subprocess.run(["git", "config", "core.autocrlf", "false"], cwd=tree, check=True)
    for patch in list_patches(PATCH_DIR):
        for rel in re.findall(r"^\+\+\+ b/(\S+)", patch.read_text(encoding="utf-8"), re.M):
            dest = tree / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            src = ROOT / rel
            if src.exists() and not dest.exists():
                dest.write_bytes(src.read_bytes().replace(b"\r\n", b"\n"))
    subprocess.run(["git", "add", "-A"], cwd=tree, check=True)
    apply_patches(PATCH_DIR, tree)
    return tree


def test_all_patches_apply_to_upstream_files(tmp_path):
    _patched_tree(tmp_path)  # raises PatchError naming the stale patch


def test_windows_action_does_not_install_cmcldeps(tmp_path):
    """MSYS2 stopped publishing mingw-w64-x86_64-cmake-cmcldeps for MINGW64 on 2026-12-07.

    Upstream dropped it on main (#1556); RB-4.1.X-VFX2025 still installs it, which fails
    the MSYS2 setup step with 'target not found'.
    """
    tree = _patched_tree(tmp_path)
    action = tree / ".github/actions/build-windows/action.yml"
    text = action.read_text(encoding="utf-8") if action.exists() else (
        ROOT / ".github/actions/build-windows/action.yml").read_text(encoding="utf-8")
    assert "mingw-w64-x86_64-cmake-cmcldeps" not in text
    assert "mingw-w64-x86_64-cmake\n" in text
