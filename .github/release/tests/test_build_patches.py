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
# Linux-only patches: outside patches/ so the macOS dependency cache key (which hashes patches/*.patch) ignores them.
LINUX_PATCH_DIR = ROOT / ".github/release/patches-linux"


def _patched_tree(tmp_path: Path, patch_dirs=(PATCH_DIR,)) -> Path:
    tree = tmp_path / "tree"
    tree.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=tree, check=True)
    subprocess.run(["git", "config", "core.autocrlf", "false"], cwd=tree, check=True)
    for patch in (p for d in patch_dirs for p in list_patches(d)):
        for rel in re.findall(r"^\+\+\+ b/(\S+)", patch.read_text(encoding="utf-8"), re.M):
            dest = tree / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            src = ROOT / rel
            if src.exists() and not dest.exists():
                dest.write_bytes(src.read_bytes().replace(b"\r\n", b"\n"))
    subprocess.run(["git", "add", "-A"], cwd=tree, check=True)
    for d in patch_dirs:
        apply_patches(d, tree)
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
    for tool in ("cmake", "which"):
        (stub / tool).chmod(0o755)  # Linux skips non-executable files on PATH and runs the real cmake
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
    # A patch can change how a dependency is built (0003 changes FFmpeg's configure flags).
    assert ".github/release/patches/*.patch" in keys[0]


def _ffmpeg_config_options(tree: Path, tmp_path: Path, with_release_options: bool) -> list:
    """Evaluates the patched ffmpeg.cmake codec block in CMake script mode, as an FFmpeg 8 build."""
    import os
    import sys

    cmake = shutil.which("cmake", path=os.pathsep.join([str(Path(sys.executable).parent), os.environ["PATH"]]))
    if cmake is None:
        import pytest
        pytest.skip("cmake not available")
    text = (tree / "cmake/dependencies/ffmpeg.cmake").read_text(encoding="utf-8")
    start = text.index("IF(NOT RV_FFMPEG_CONFIG_OPTIONS)")
    end = text.index("\nENDIF()", start) + len("\nENDIF()")
    probe = tmp_path / "probe.cmake"
    pre = f'include("{(ROOT / ".github/release/release-options.cmake").as_posix()}")\n' if with_release_options else ""
    probe.write_text("cmake_minimum_required(VERSION 3.16)\n" + pre + "set(RV_FFMPEG_8 ON)\n" + text[start:end] + '\nmessage("${RV_FFMPEG_CONFIG_OPTIONS}")\n')
    res = subprocess.run([cmake, "-P", str(probe)], check=True, capture_output=True, text=True,
                         env={k: v for k, v in os.environ.items() if k != "RV_PRORES_SDK_ZIP"})
    return res.stderr.strip().split(";")


def test_release_options_leave_no_codec_disabled(tmp_path):
    """FFmpeg's vp9 decoder selects vp9_parser; upstream's unconditional --disable-parser=vp9 drops it."""
    opts = _ffmpeg_config_options(_patched_tree_with(tmp_path, "cmake/dependencies/ffmpeg.cmake"), tmp_path, True)
    assert not [o for o in opts if o.startswith(("--disable-decoder=", "--disable-encoder="))], opts
    assert "--disable-parser=vp9" not in opts


def test_upstream_default_still_disables_vp9_parser(tmp_path):
    opts = _ffmpeg_config_options(_patched_tree_with(tmp_path, "cmake/dependencies/ffmpeg.cmake"), tmp_path, False)
    assert "--disable-parser=vp9" in opts and "--disable-decoder=prores" in opts


def test_macos_deps_cache_excludes_sdk_files(tmp_path):
    """The fork is public; fork PR workflows can restore its caches. SDKs must not be in them.

    actions/cache globs with implicitDescendants off, so a "!" line only removes a path that one of
    the include lines yields itself: ./_build/RV_DEPS_* yields RV_DEPS_BMD and RV_DEPS_APPLE, but
    ./_build/cmake/dependencies is archived whole. ExternalProject keeps its done-stamps in
    <binary dir>/<name>-prefix under that folder, and a cached stamp without the cached sources
    skips unpacking (seen once Ninja's log is present), so the stamps are deleted before saving.
    """
    import yaml

    tree = _patched_tree(tmp_path)
    steps = yaml.safe_load((tree / ".github/actions/build-macos/action.yml").read_text(encoding="utf-8"))["runs"]["steps"]
    caches = [s for s in steps if s.get("uses", "").startswith(("actions/cache/restore@", "actions/cache/save@"))]
    paths = [s["with"]["path"].split() for s in caches]
    assert len(paths) == 2 and paths[0] == paths[1]
    assert "!./_build/RV_DEPS_BMD" in paths[0] and "!./_build/RV_DEPS_APPLE" in paths[0]
    assert paths[0].index("./_build/RV_DEPS_*") < paths[0].index("!./_build/RV_DEPS_BMD")
    # Exclusions under a folder that is archived whole would only pretend to protect something.
    assert [p for p in paths[0] if p.startswith("!") and not p.startswith("!./_build/RV_DEPS_")] == []
    assert not [p for p in paths[0] if p.startswith("!./_build/RV_DEPS_DOWNLOAD")]

    save = steps.index(caches[1])
    drop = steps[save - 1]
    assert "if" not in drop, "must run whenever the save step can"
    for stamps in ("_build/cmake/dependencies/RV_DEPS_BMD-prefix", "_build/cmake/dependencies/RV_DEPS_APPLE-prefix"):
        assert stamps in drop["run"], stamps
    assert drop["run"].lstrip().startswith("rm -rf ")


def _patched_tree_with(tmp_path: Path, rel: str) -> Path:
    """The patched tree, with the upstream copy of `rel` when no patch touches it."""
    tree = _patched_tree(tmp_path)
    dest = tree / rel
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes((ROOT / rel).read_bytes())
    return tree


def test_macos_action_unlinks_homebrew_libs_only_under_floor(tmp_path):
    """Intel runners search /usr/local by default; the Big Sur floor needs these Homebrew libs hidden."""
    import yaml

    tree = _patched_tree(tmp_path)
    doc = yaml.safe_load((tree / ".github/actions/build-macos/action.yml").read_text(encoding="utf-8"))
    run = next(s["run"] for s in doc["runs"]["steps"] if s.get("name") == "Install Homebrew dependencies")
    unlink = run.index('brew unlink "$formula"')
    assert run.index("brew install") < unlink
    assert 'if [[ -n "${MACOSX_DEPLOYMENT_TARGET:-}" ]]' in run[:unlink]
    assert "for formula in gettext gdbm zstd xz" in run
    # Formatters the build never uses; on Intel they compile llvm/rust from source for hours.
    install = next(ln for ln in run.splitlines() if "brew install --formula ninja" in ln).split()
    for unused in ("black", "clang-format", "ccache", "python", "python-tk", "glew", "meson"):
        assert unused not in install, unused
    # dav1d still needs meson; pip installs it without Homebrew building python@3.15 and cmake.
    assert "python3 -m pip install meson" in run


def test_breakpad_dump_syms_gets_the_deployment_target(tmp_path):
    """xcodebuild ignores CMake's deployment target; dump_syms declared macOS 15.5."""
    tree = _patched_tree(tmp_path)
    text = (tree / "cmake/dependencies/breakpad.cmake").read_text(encoding="utf-8")
    assert "MACOSX_DEPLOYMENT_TARGET=${CMAKE_OSX_DEPLOYMENT_TARGET}" in text
    assert "-configuration Release ${_xcodebuild_deployment_target}" in text


def test_linux_patches_apply_after_shared_patches(tmp_path):
    _patched_tree(tmp_path, (PATCH_DIR, LINUX_PATCH_DIR))


def test_linux_configure_uses_release_initial_cache_when_set(tmp_path):
    tree = _patched_tree(tmp_path, (PATCH_DIR, LINUX_PATCH_DIR))
    args = _configure_args(tree, "build-linux", tmp_path, RV_CMAKE_INITIAL_CACHE="/w/release options.cmake")
    assert args[args.index("-C") + 1] == "/w/release options.cmake"
    assert "-C" not in _configure_args(tree, "build-linux", tmp_path)


def test_linux_cleanup_keeps_ffmpeg_config_header(tmp_path):
    """check_ffmpeg_codecs.py reads _build/RV_DEPS_FFMPEG/src/config_components.h after the action returns."""
    import os

    import yaml

    tree = _patched_tree(tmp_path, (PATCH_DIR, LINUX_PATCH_DIR))
    doc = yaml.safe_load((tree / ".github/actions/build-linux/action.yml").read_text(encoding="utf-8"))
    run = next(s["run"] for s in doc["runs"]["steps"] if s.get("name") == "Free some spaces for the install steps")
    work = tmp_path / "work"
    header = work / "_build/RV_DEPS_FFMPEG/src/config_components.h"
    for f in (header, work / "_build/RV_DEPS_OIIO/x", work / "_build/_deps/y"):
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("#define CONFIG_PRORES_DECODER 1\n" if f == header else "x")
    temp = tmp_path / "runner-temp"
    temp.mkdir()
    env = {**os.environ, "RUNNER_TEMP": temp.as_posix()}
    subprocess.run([shutil.which("bash"), "-e", "-c", run], cwd=work, check=True, env=env)
    assert header.read_text() == "#define CONFIG_PRORES_DECODER 1\n"
    assert not (work / "_build/RV_DEPS_OIIO").exists() and not (work / "_build/_deps").exists()


def test_linux_cleanup_without_ffmpeg_header_still_succeeds(tmp_path):
    import os

    import yaml

    tree = _patched_tree(tmp_path, (PATCH_DIR, LINUX_PATCH_DIR))
    doc = yaml.safe_load((tree / ".github/actions/build-linux/action.yml").read_text(encoding="utf-8"))
    run = next(s["run"] for s in doc["runs"]["steps"] if s.get("name") == "Free some spaces for the install steps")
    work = tmp_path / "work"
    (work / "_build/RV_DEPS_OIIO").mkdir(parents=True)
    env = {**os.environ, "RUNNER_TEMP": tmp_path.as_posix()}
    subprocess.run([shutil.which("bash"), "-e", "-c", run], cwd=work, check=True, env=env)
    assert not (work / "_build/RV_DEPS_FFMPEG").exists() and not (work / "_build/RV_DEPS_OIIO").exists()


def test_macos_cache_key_does_not_cover_linux_patches():
    assert LINUX_PATCH_DIR.parent == PATCH_DIR.parent and LINUX_PATCH_DIR.name != PATCH_DIR.name
    assert list(LINUX_PATCH_DIR.glob("*.patch")) and not list(PATCH_DIR.glob("*linux*"))
