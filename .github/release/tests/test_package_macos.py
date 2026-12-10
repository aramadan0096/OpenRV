"""Runs package-macos.sh with stub macOS tools, so it works on any OS with bash."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "package-macos.sh"
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(BASH is None, reason="bash not available")


def _stubs(tmp_path: Path, hdiutil_failures: int) -> Path:
    stub = tmp_path / "stubs"
    stub.mkdir()
    (tmp_path / "hdiutil-count").write_text("0")
    scripts = {
        "codesign": "exit 0",
        "ditto": 'mkdir -p "$2" && cp -R "$1"/. "$2"/',
        "ln": "exit 0",
        "hdiutil": (
            f'n=$(( $(cat "{(tmp_path / "hdiutil-count").as_posix()}") + 1 )); '
            f'echo "$n" > "{(tmp_path / "hdiutil-count").as_posix()}"; '
            f'if [ "$n" -le {hdiutil_failures} ]; then echo "hdiutil: create failed - Resource busy" >&2; exit 1; fi; '
            'for last; do :; done; touch "$last"'
        ),
    }
    for name, body in scripts.items():
        p = stub / name
        p.write_bytes(("#!/usr/bin/env bash\n" + body + "\n").encode())
        p.chmod(0o755)
    return stub


def _run(tmp_path: Path, failures: int):
    app = tmp_path / "RV.app"
    (app / "Contents").mkdir(parents=True)
    stub = _stubs(tmp_path, failures)
    env = dict(os.environ, PATH=f"{stub.as_posix()}{os.pathsep}{os.environ['PATH']}", HDIUTIL_RETRY_DELAY="0")
    if os.name == "nt":
        env["PATH"] = f"{stub}{os.pathsep}{os.environ['PATH']}"
    res = subprocess.run([BASH, SCRIPT.as_posix(), app.as_posix(), "v1", "arm64", (tmp_path / "out").as_posix()],
                         capture_output=True, text=True, env=env)
    return res, int((tmp_path / "hdiutil-count").read_text())


def test_hdiutil_busy_is_retried(tmp_path):
    res, calls = _run(tmp_path, failures=2)
    assert res.returncode == 0, res.stderr
    assert calls == 3
    assert (tmp_path / "out/OpenRV-v1-macos-arm64.dmg").exists()


def test_hdiutil_gives_up_after_five_attempts(tmp_path):
    res, calls = _run(tmp_path, failures=99)
    assert res.returncode != 0
    assert calls == 5
