"""Runs fetch-prores-sdk.sh against local file:// URLs, so it works on any OS with bash and curl."""
import os
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "fetch-prores-sdk.sh"
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(BASH is None or shutil.which("curl") is None, reason="bash/curl not available")


def _run(tmp_path, url=None, version=None):
    gh_env = tmp_path / "github_env"
    gh_env.write_text("")
    env = {k: v for k, v in os.environ.items() if k not in ("PRORES_SDK_URL", "PRORES_SDK_VERSION")}
    env["GITHUB_ENV"] = str(gh_env)
    if url is not None:
        env["PRORES_SDK_URL"] = url
    if version is not None:
        env["PRORES_SDK_VERSION"] = version
    res = subprocess.run([BASH, SCRIPT.as_posix(), (tmp_path / "dest").as_posix()],
                         env=env, capture_output=True, text=True)
    return res, gh_env.read_text()


def _sdk_zip(tmp_path) -> Path:
    z = tmp_path / "upload" / "anything.zip"
    z.parent.mkdir()
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("ProResDecoder.lib", b"lib")
    return z


def _exported(gh_env: str) -> Path:
    lines = [ln for ln in gh_env.splitlines() if ln.startswith("RV_PRORES_SDK_ZIP=")]
    assert len(lines) == 1, gh_env
    return Path(lines[0].split("=", 1)[1])


def test_no_secret_skips_quietly(tmp_path):
    res, gh_env = _run(tmp_path)
    assert res.returncode == 0, res.stderr
    assert gh_env == "" and not (tmp_path / "dest").exists()
    assert "PRORES_SDK_URL" in res.stdout  # a ::notice:: says why ProRes SDK is off


def test_downloads_and_exports_path(tmp_path):
    src = _sdk_zip(tmp_path)
    res, gh_env = _run(tmp_path, url=src.as_uri())
    assert res.returncode == 0, res.stderr
    out = _exported(gh_env)
    # prores.cmake takes the SDK version from the file name: ".*[-_]([0-9A-Z]+)\.zip"
    assert out.name == "ProResDecoder-SDK.zip"
    assert out.resolve() == (tmp_path / "dest" / "ProResDecoder-SDK.zip").resolve()
    assert out.read_bytes() == src.read_bytes()


def test_version_variable_names_the_zip(tmp_path):
    res, gh_env = _run(tmp_path, url=_sdk_zip(tmp_path).as_uri(), version="15B54")
    assert res.returncode == 0, res.stderr
    assert _exported(gh_env).name == "ProResDecoder-15B54.zip"


def test_rejects_version_prores_cmake_cannot_parse(tmp_path):
    res, gh_env = _run(tmp_path, url=_sdk_zip(tmp_path).as_uri(), version="15.b")
    assert res.returncode != 0 and "::error::" in res.stdout
    assert gh_env == ""


def test_rejects_a_download_that_is_not_a_zip(tmp_path):
    page = tmp_path / "login.html"
    page.write_text("<html>sign in</html>")
    res, gh_env = _run(tmp_path, url=page.as_uri())
    assert res.returncode != 0 and "::error::" in res.stdout
    assert gh_env == ""


def test_failed_download_fails_the_step(tmp_path):
    res, gh_env = _run(tmp_path, url=(tmp_path / "missing.zip").as_uri())
    assert res.returncode != 0
    assert gh_env == ""
