import io
import os
import tarfile

import pytest

from smoke_linux import ldd_missing, main


def test_ldd_missing_parses_not_found():
    out = "\tlibfoo.so.1 => not found\n\tlibc.so.6 => /lib64/libc.so.6 (0x7f)\n\tlibbar.so => not found\n"
    assert ldd_missing(out) == ["libfoo.so.1", "libbar.so"]


def test_ldd_missing_none():
    assert ldd_missing("\tlinux-vdso.so.1 (0x7ffd)\n\t/lib64/ld-linux-x86-64.so.2 (0x7f)\n") == []


def _tarball(tmp_path, rv_script: bytes):
    tgz = tmp_path / "OpenRV-v-linux-rocky9-x86_64.tar.gz"
    with tarfile.open(tgz, "w:gz") as tf:
        for name, data, mode in (("OpenRV-v/bin/rv", rv_script, 0o755), ("OpenRV-v/lib/readme.txt", b"x", 0o644)):
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), mode
            tf.addfile(info, io.BytesIO(data))
    return tgz


@pytest.mark.skipif(os.name == "nt", reason="runs bin/rv directly; prepare runs this on Linux")
def test_cli_passes_when_rv_prints_version(tmp_path, capsys):
    tgz = _tarball(tmp_path, b"#!/bin/sh\necho \"RV 4.1.0 QPA=$QT_QPA_PLATFORM\"\n")
    assert main(["--tarball", str(tgz), "--work", str(tmp_path / "w")]) == 0
    assert "RV 4.1.0 QPA=offscreen" in capsys.readouterr().out


@pytest.mark.skipif(os.name == "nt", reason="runs bin/rv directly; prepare runs this on Linux")
def test_cli_fails_when_rv_cannot_start(tmp_path, capsys):
    tgz = _tarball(tmp_path, b"#!/bin/sh\necho 'cannot open display' >&2\nexit 3\n")
    assert main(["--tarball", str(tgz), "--work", str(tmp_path / "w")]) == 1
    assert "::error::" in capsys.readouterr().out
