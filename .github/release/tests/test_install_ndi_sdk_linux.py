"""Runs install-ndi-sdk-linux.sh against a local file:// tarball holding a fake NDI installer."""
import io
import os
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "install-ndi-sdk-linux.sh"
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(BASH is None or shutil.which("curl") is None, reason="bash/curl not available")

# Like NDI's installer: shows the licence, unpacks only after reading "y".
FAKE_INSTALLER = """#!/usr/bin/env bash
echo "NDI licence text"
read -r answer
[ "$answer" = "y" ] || { echo "licence not accepted"; exit 1; }
mkdir -p "NDI SDK for Linux/include" "NDI SDK for Linux/lib/x86_64-linux-gnu"
echo "// h" > "NDI SDK for Linux/include/Processing.NDI.Lib.h"
LIBS
"""


def _tarball(tmp_path, libs=("libndi.so.6.2.1",)) -> Path:
    body = "\n".join(f'echo x > "NDI SDK for Linux/lib/x86_64-linux-gnu/{n}"' for n in libs)
    data = FAKE_INSTALLER.replace("LIBS", body).encode()
    tgz = tmp_path / "upload" / "Install_NDI_SDK_v6_Linux.tar.gz"
    tgz.parent.mkdir()
    with tarfile.open(tgz, "w:gz") as tf:
        info = tarfile.TarInfo("Install_NDI_SDK_v6_Linux.sh")
        info.size, info.mode = len(data), 0o755
        tf.addfile(info, io.BytesIO(data))
    return tgz


def _run(tmp_path, url):
    gh_env = tmp_path / "github_env"
    gh_env.write_text("")
    env = {**os.environ, "GITHUB_ENV": str(gh_env), "NDI_SDK_LINUX_URL": url}
    res = subprocess.run([BASH, SCRIPT.as_posix(), (tmp_path / "ndi").as_posix()],
                         env=env, capture_output=True, text=True)
    return res, gh_env.read_text()


def test_installs_and_exports_sdk_root(tmp_path):
    res, gh_env = _run(tmp_path, _tarball(tmp_path).as_uri())
    assert res.returncode == 0, res.stdout + res.stderr
    assert "NDI SDK for Linux 6.2.1" in res.stdout
    lines = [ln for ln in gh_env.splitlines() if ln.startswith("NDI_SDK_ROOT=")]
    assert len(lines) == 1
    root = lines[0].split("=", 1)[1]
    if os.name == "nt":  # Git Bash reports /c/... paths
        root = subprocess.run(["cygpath", "-w", root], capture_output=True, text=True, check=True).stdout.strip()
    root = Path(root)
    assert (root / "include/Processing.NDI.Lib.h").is_file()
    assert (root / "lib/x86_64-linux-gnu/libndi.so.6.2.1").is_file()


def test_failed_download_fails(tmp_path):
    res, gh_env = _run(tmp_path, (tmp_path / "missing.tar.gz").as_uri())
    assert res.returncode != 0 and "::error::" in res.stdout and gh_env == ""


def test_no_library_fails(tmp_path):
    res, gh_env = _run(tmp_path, _tarball(tmp_path, libs=()).as_uri())
    assert res.returncode != 0 and "libndi" in res.stdout and gh_env == ""
