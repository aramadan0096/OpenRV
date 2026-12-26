"""Runs fetch-decklink-sdk.sh against local file:// URLs, so it works on any OS with bash and curl."""
import hashlib
import os
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "fetch-decklink-sdk.sh"
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(BASH is None or shutil.which("curl") is None, reason="bash/curl not available")

OWN_ENV = ("DECKLINK_SDK_URL", "DECKLINK_SDK_VERSION", "DECKLINK_SDK_SHA256", "GITHUB_REF_TYPE", "RELEASE_BUILD")


def _run(tmp_path, url=None, version=None, sha=None, ref_type=None, dest=None, release=None):
    gh_env = tmp_path / "github_env"
    gh_env.write_text("")
    env = {k: v for k, v in os.environ.items() if k not in OWN_ENV}
    env["GITHUB_ENV"] = str(gh_env)
    for name, value in (("DECKLINK_SDK_URL", url), ("DECKLINK_SDK_VERSION", version),
                        ("DECKLINK_SDK_SHA256", sha), ("GITHUB_REF_TYPE", ref_type), ("RELEASE_BUILD", release)):
        if value is not None:
            env[name] = value
    res = subprocess.run([BASH, SCRIPT.as_posix(), dest or (tmp_path / "dest").as_posix()],
                         env=env, capture_output=True, text=True)
    return res, gh_env.read_text()


def _sdk_zip(tmp_path) -> Path:
    z = tmp_path / "upload" / "anything.zip"
    z.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("Blackmagic DeckLink SDK 15.0/Mac/include/DeckLinkAPI.h", b"// header")
    return z


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _exported(gh_env: str) -> Path:
    lines = [ln for ln in gh_env.splitlines() if ln.startswith("RV_DECKLINK_SDK_ZIP=")]
    assert len(lines) == 1, gh_env
    return Path(lines[0].split("=", 1)[1])


def _dest_files(tmp_path):
    dest = tmp_path / "dest"
    return list(dest.iterdir()) if dest.exists() else []


def test_no_secret_skips_quietly(tmp_path):
    res, gh_env = _run(tmp_path)
    assert res.returncode == 0, res.stderr
    assert gh_env == "" and not (tmp_path / "dest").exists()
    assert "DECKLINK_SDK_URL" in res.stdout  # a ::notice:: says why DeckLink is off


def test_release_build_without_secret_fails(tmp_path):
    # A release (tag push or the Publish release box) must never silently lack DeckLink output.
    res, gh_env = _run(tmp_path, release="true")
    assert res.returncode != 0 and "::error::" in res.stdout
    assert gh_env == ""


def test_tag_ref_alone_is_not_a_release_build(tmp_path):
    # A Run workflow on a tag ref with the box unticked publishes nothing, so it may build without DeckLink.
    res, gh_env = _run(tmp_path, ref_type="tag")
    assert res.returncode == 0, res.stdout + res.stderr
    assert gh_env == "" and "::notice::" in res.stdout


def test_downloads_and_exports_path(tmp_path):
    src = _sdk_zip(tmp_path)
    res, gh_env = _run(tmp_path, url=src.as_uri(), sha=_sha(src))
    assert res.returncode == 0, res.stdout + res.stderr
    out = _exported(gh_env)
    # bmd.cmake takes the SDK version from the file name: ".*_([0-9]+\.[0-9]+(\.[0-9]+)?).*"
    assert out.name == "Blackmagic_DeckLink_SDK_15.0.zip"
    assert out.resolve() == (tmp_path / "dest" / "Blackmagic_DeckLink_SDK_15.0.zip").resolve()
    assert out.read_bytes() == src.read_bytes()


def test_version_variable_names_the_zip(tmp_path):
    src = _sdk_zip(tmp_path)
    res, gh_env = _run(tmp_path, url=src.as_uri(), version="12.9.1", sha=_sha(src))
    assert res.returncode == 0, res.stdout + res.stderr
    assert _exported(gh_env).name == "Blackmagic_DeckLink_SDK_12.9.1.zip"


@pytest.mark.parametrize("bad", ["14", "14.1b", "14.1;rm", "../14.1"])
def test_rejects_version_bmd_cmake_cannot_parse(tmp_path, bad):
    src = _sdk_zip(tmp_path)
    res, gh_env = _run(tmp_path, url=src.as_uri(), version=bad, sha=_sha(src))
    assert res.returncode != 0 and "::error::" in res.stdout
    assert gh_env == ""


def test_default_checksum_is_the_pinned_15_0_zip(tmp_path):
    # Without DECKLINK_SDK_SHA256 the script expects Blackmagic's 15.0 zip, which this test zip is not.
    res, gh_env = _run(tmp_path, url=_sdk_zip(tmp_path).as_uri())
    assert res.returncode != 0 and "::error::" in res.stdout and "SHA-256" in res.stdout
    assert "4617f0db634e5ef3ee24a6ade03616e15c837d19f3a9a1e220dc34a7916a2673" in res.stdout
    assert gh_env == ""


def test_checksum_mismatch_fails_and_removes_file(tmp_path):
    res, gh_env = _run(tmp_path, url=_sdk_zip(tmp_path).as_uri(), sha="0" * 64)
    assert res.returncode != 0 and "::error::" in res.stdout
    assert gh_env == "" and _dest_files(tmp_path) == []


def test_rejects_a_download_that_is_not_a_zip(tmp_path):
    page = tmp_path / "preview.html"
    page.write_text("<html>Dropbox preview</html>")
    res, gh_env = _run(tmp_path, url=page.as_uri(), sha=_sha(page))
    assert res.returncode != 0 and "::error::" in res.stdout
    assert gh_env == "" and _dest_files(tmp_path) == []


def test_failed_download_fails_the_step(tmp_path):
    res, gh_env = _run(tmp_path, url=(tmp_path / "missing.zip").as_uri())
    assert res.returncode != 0 and "::error::" in res.stdout
    assert gh_env == ""


def test_url_never_printed(tmp_path):
    page = tmp_path / "secret-link-preview.html"
    page.write_text("<html>Dropbox preview</html>")
    src = _sdk_zip(tmp_path)
    cases = [
        dict(url=(tmp_path / "secret-link-missing.zip").as_uri()),
        dict(url=page.as_uri(), sha=_sha(page)),
        dict(url=src.as_uri(), sha="0" * 64),
        dict(url=src.as_uri(), version="bad", sha=_sha(src)),
        dict(url=src.as_uri(), sha=_sha(src)),
    ]
    for kw in cases:
        res, _ = _run(tmp_path, **kw)
        assert kw["url"] not in res.stdout + res.stderr, kw
        assert "secret-link" not in res.stdout + res.stderr, kw


def test_checksum_ok_when_dest_path_has_backslashes(tmp_path):
    # GitHub's Windows runners give RUNNER_TEMP as D:\a\_temp. GNU sha256sum escapes a file name
    # containing a backslash and then prefixes the hash with "\", which broke the comparison.
    src = _sdk_zip(tmp_path)
    res, gh_env = _run(tmp_path, url=src.as_uri(), sha=_sha(src), dest=str(tmp_path) + "\\dest")
    assert res.returncode == 0, res.stdout + res.stderr
    assert _exported(gh_env).read_bytes() == src.read_bytes()
