import pytest

from check_ffmpeg_codecs import REQUIRED_DECODERS, REQUIRED_ENCODERS, find_header, main, missing_codecs


def _header(off=()):
    lines = []
    for kind, names in (("DECODER", REQUIRED_DECODERS), ("ENCODER", REQUIRED_ENCODERS)):
        for n in names:
            on = 0 if (n, kind) in off else 1
            lines.append(f"#define CONFIG_{n.upper()}_{kind} {on}")
    lines.append("#define CONFIG_VP9_CUVID_DECODER 0")  # hardware: not required
    return "\n".join(lines) + "\n"


def _build(tmp_path, text):
    h = tmp_path / "_build/RV_DEPS_FFMPEG/src/config_components.h"
    h.parent.mkdir(parents=True)
    h.write_text(text)
    return tmp_path / "_build"


def test_all_enabled_passes(tmp_path, capsys):
    assert main(["--build-dir", str(_build(tmp_path, _header()))]) == 0
    assert "prores" in capsys.readouterr().out


def test_names_each_missing_codec(tmp_path, capsys):
    build = _build(tmp_path, _header(off={("vp9", "DECODER"), ("prores_ks", "ENCODER")}))
    assert missing_codecs((build / "RV_DEPS_FFMPEG/src/config_components.h").read_text()) == \
        ["vp9 decoder", "prores_ks encoder"]
    assert main(["--build-dir", str(build)]) == 1
    out = capsys.readouterr().out
    assert "::error::" in out and "vp9 decoder" in out and "prores_ks encoder" in out


def test_absent_define_counts_as_missing(tmp_path):
    text = _header().replace("#define CONFIG_HEVC_DECODER 1\n", "")
    assert missing_codecs(text) == ["hevc decoder"]


def test_no_header_is_an_error(tmp_path, capsys):
    (tmp_path / "_build").mkdir()
    assert main(["--build-dir", str(tmp_path / "_build")]) == 2
    assert "::error::" in capsys.readouterr().out


def test_find_header_location(tmp_path):
    build = _build(tmp_path, _header())
    assert find_header(build) == build / "RV_DEPS_FFMPEG/src/config_components.h"


@pytest.mark.parametrize("name", ["prores", "dnxhd", "hevc", "vp9", "aac", "ac3", "eac3", "mpeg2video"])
def test_requires_the_codecs_artists_use(name):
    assert name in REQUIRED_DECODERS
