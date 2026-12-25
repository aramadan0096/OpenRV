"""Checks release-options.cmake, the initial cache (-C) the patched build actions load."""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
OPTIONS = ROOT / ".github/release/release-options.cmake"
FFMPEG = ROOT / "cmake/dependencies/ffmpeg.cmake"
MIO_INIT = ROOT / "src/lib/image/mio_ffmpeg/init.cpp"
CMAKE = shutil.which("cmake", path=os.pathsep.join([str(Path(sys.executable).parent), os.environ.get("PATH", "")]))
pytestmark = pytest.mark.skipif(CMAKE is None, reason="cmake not available")


def _upstream_nonfree(name: str) -> set:
    """Every codec upstream's ffmpeg.cmake disables by default, including the FFmpeg-8-only additions."""
    text = FFMPEG.read_text(encoding="utf-8")
    block = re.search(rf"SET\(\s*{name}\s+(.*?)\)", text, re.S).group(1)
    return set(re.findall(r'"([^"]+)"', block)) | set(re.findall(rf'LIST\(APPEND {name} "([^"]+)"\)', text))


def _runtime_blocked() -> set:
    """Codecs RV's FFmpeg plugin refuses at runtime unless named in the decoder enable list."""
    return set(re.findall(r"__FFMPEG_ENABLE_NON_FREE_DECODER_(\w+)", MIO_INIT.read_text(encoding="utf-8")))


def _cache(tmp_path: Path, **env_extra) -> dict:
    """Loads the file in CMake script mode (no compiler or generator needed) and reads the values back."""
    probe = tmp_path / "probe.cmake"
    probe.write_text(
        'include("${OPTS}")\n'
        "foreach(v RV_FFMPEG_NON_FREE_DECODERS_TO_ENABLE RV_FFMPEG_NON_FREE_ENCODERS_TO_ENABLE"
        " RV_DEPS_APPLE_PRORES_SDK_ZIP_PATH RV_DEPS_BMD_DECKLINK_SDK_ZIP_PATH)\n"
        '  message("${v}=${${v}}")\n'
        "endforeach()\n")
    env = {k: v for k, v in os.environ.items() if k not in ("RV_PRORES_SDK_ZIP", "RV_DECKLINK_SDK_ZIP")}
    env.update(env_extra)
    res = subprocess.run([CMAKE, f"-DOPTS={OPTIONS.as_posix()}", "-P", str(probe)],
                         check=True, env=env, capture_output=True, text=True)
    return dict(line.split("=", 1) for line in res.stderr.splitlines() if "=" in line)


def test_enables_every_upstream_nonfree_decoder(tmp_path):
    got = set(_cache(tmp_path)["RV_FFMPEG_NON_FREE_DECODERS_TO_ENABLE"].split(";"))
    assert got == _upstream_nonfree("NON_FREE_DECODERS_TO_DISABLE") | _runtime_blocked()


def test_runtime_block_list_is_parsed():
    # hevc and mpeg2video are built by FFmpeg but refused by RV's plugin unless listed.
    assert {"hevc", "mpeg2video", "prores_ks", "svq3"} <= _runtime_blocked()


def test_enables_every_upstream_nonfree_encoder(tmp_path):
    got = set(_cache(tmp_path)["RV_FFMPEG_NON_FREE_ENCODERS_TO_ENABLE"].split(";"))
    assert got == _upstream_nonfree("NON_FREE_ENCODERS_TO_DISABLE")


def test_prores_sdk_stays_off_without_the_zip(tmp_path):
    assert not _cache(tmp_path).get("RV_DEPS_APPLE_PRORES_SDK_ZIP_PATH")


def test_prores_sdk_path_comes_from_env(tmp_path):
    cache = _cache(tmp_path, RV_PRORES_SDK_ZIP="D:/a/_temp/prores/ProResDecoder-15B54.zip")
    assert cache["RV_DEPS_APPLE_PRORES_SDK_ZIP_PATH"] == "D:/a/_temp/prores/ProResDecoder-15B54.zip"


def test_decklink_stays_off_without_the_zip(tmp_path):
    assert not _cache(tmp_path).get("RV_DEPS_BMD_DECKLINK_SDK_ZIP_PATH")


def test_decklink_path_comes_from_env(tmp_path):
    z = "C:/t/decklink-sdk/Blackmagic_DeckLink_SDK_14.1.zip"
    assert _cache(tmp_path, RV_DECKLINK_SDK_ZIP=z)["RV_DEPS_BMD_DECKLINK_SDK_ZIP_PATH"] == z


def test_post_build_check_only_requires_listed_codecs(tmp_path):
    from check_ffmpeg_codecs import REQUIRED_DECODERS, REQUIRED_ENCODERS

    cache = _cache(tmp_path)
    assert set(REQUIRED_DECODERS) <= set(cache["RV_FFMPEG_NON_FREE_DECODERS_TO_ENABLE"].split(";")) | {"aac_fixed"}
    assert set(REQUIRED_ENCODERS) <= set(cache["RV_FFMPEG_NON_FREE_ENCODERS_TO_ENABLE"].split(";")) | {"prores_aw", "prores_ks"}
