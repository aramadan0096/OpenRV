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


def _configure_args(tree: Path, action: str, tmp_path: Path, **env_extra) -> list:
    """Runs the patched 'Configure OpenRV' step with a stub cmake that records its arguments."""
    import os

    import yaml

    doc = yaml.safe_load((tree / f".github/actions/{action}/action.yml").read_text(encoding="utf-8"))
    run = next(s["run"] for s in doc["runs"]["steps"] if s.get("name") == "Configure OpenRV")
    run = re.sub(r"\$\{\{[^}]*\}\}", "X", run)
    stub = tmp_path / "stub"
    stub.mkdir(exist_ok=True)
    log = tmp_path / "args.log"
    (stub / "cmake").write_bytes(b'#!/usr/bin/env bash\nprintf "%s\\n" "$@" >> "$ARGS_LOG"\n')
    (stub / "which").write_bytes(b"#!/usr/bin/env bash\ntrue\n")
    log.write_text("")
    env = {k: v for k, v in os.environ.items() if k != "RV_CMAKE_INITIAL_CACHE"}
    env.update(env_extra, ARGS_LOG=str(log), PATH=os.pathsep.join([str(stub), env["PATH"]]))
    subprocess.run([shutil.which("bash"), "-c", run], check=True, env=env)
    return log.read_text().splitlines()


def test_configure_uses_release_initial_cache_when_set(tmp_path):
    """The release workflow sets RV_CMAKE_INITIAL_CACHE to release-options.cmake (codecs, ProRes SDK)."""
    tree = _patched_tree(tmp_path)
    for action in ("build-windows", "build-macos"):
        args = _configure_args(tree, action, tmp_path, RV_CMAKE_INITIAL_CACHE="/w/release options.cmake")
        assert "-C" in args and args[args.index("-C") + 1] == "/w/release options.cmake", (action, args)


def test_configure_unchanged_without_initial_cache(tmp_path):
    tree = _patched_tree(tmp_path)
    for action in ("build-windows", "build-macos"):
        assert "-C" not in _configure_args(tree, action, tmp_path), action


def test_macos_deps_cache_key_tracks_release_options(tmp_path):
    """FFmpeg is cached with the other deps: changing the codec list must not reuse a stale FFmpeg."""
    import yaml

    tree = _patched_tree(tmp_path)
    doc = yaml.safe_load((tree / ".github/actions/build-macos/action.yml").read_text(encoding="utf-8"))
    keys = [s["with"]["key"] for s in doc["runs"]["steps"]
            if s.get("uses", "").startswith(("actions/cache/restore@", "actions/cache/save@"))]
    assert len(keys) == 2 and keys[0] == keys[1]
    assert ".github/release/release-options.cmake" in keys[0] and "CYCOMMON.cmake" in keys[0]
