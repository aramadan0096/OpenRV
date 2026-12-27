import fnmatch
import io
import os
import tarfile
from pathlib import Path

import pytest

from smoke_linux import classify, ldd_missing, ldd_version_errors, main, read_ignores

ROOT = Path(__file__).resolve().parents[3]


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


def test_ldd_version_errors_catch_newer_glibc():
    err = "bin/rv.bin: /lib64/libc.so.6: version `GLIBC_2.38' not found (required by bin/rv.bin)\n"
    assert ldd_version_errors(err) == ["/lib64/libc.so.6: version `GLIBC_2.38' not found (required by bin/rv.bin)"]
    assert ldd_version_errors("\tlibc.so.6 => /lib64/libc.so.6 (0x7f)\n") == []


def test_read_ignores_takes_glob_then_sonames(tmp_path):
    f = tmp_path / "ignore.txt"
    f.write_text("# why\n*/sqldrivers/* libpq.so.5 libodbc.so.2  # unused drivers\n\n", encoding="utf-8")
    assert read_ignores(f) == [("*/sqldrivers/*", frozenset({"libpq.so.5", "libodbc.so.2"}))]


def test_read_ignores_refuses_glob_without_soname(tmp_path):
    f = tmp_path / "ignore.txt"
    f.write_text("*/sqldrivers/*\n", encoding="utf-8")
    with pytest.raises(ValueError):
        read_ignores(f)


def test_classify_soname_shipped_in_package_is_resolved():
    missing = {"libshiboken6.abi3.so.6.5": ["lib/python3.11/site-packages/PySide6/QtCore.abi3.so"]}
    assert classify(missing, {"libshiboken6.abi3.so.6.5"}, []) == ({}, {})


def test_classify_ignore_is_scoped_to_soname_and_needing_file():
    ignores = [("*/sqldrivers/*", frozenset({"libpq.so.5"}))]
    missing = {"libpq.so.5": ["plugins/Qt/sqldrivers/libqsqlpsql.so", "bin/rv.bin"],
               "libodbc.so.2": ["plugins/Qt/sqldrivers/libqsqlodbc.so"]}
    errors, warnings = classify(missing, set(), ignores)
    assert warnings == {"libpq.so.5": ["plugins/Qt/sqldrivers/libqsqlpsql.so"]}
    assert errors == {"libpq.so.5": ["bin/rv.bin"], "libodbc.so.2": ["plugins/Qt/sqldrivers/libqsqlodbc.so"]}


def test_real_ignore_list_never_covers_what_rv_needs():
    ignores = read_ignores(ROOT / ".github/release/linux-ldd-ignore.txt")
    assert ignores
    core = ["bin/rv.bin", "bin/rvio.bin", "lib/libQt6XcbQpa.so.6.5.3", "lib/libQt6Gui.so.6.5.3",
            "plugins/Qt/platforms/libqxcb.so", "plugins/Qt/xcbglintegrations/libqxcb-glx-integration.so",
            "plugins/Output/NDI.so", "plugins/Output/BlackMagicDevices.so", "lib/libndi.so.6",
            "lib/python3.11/site-packages/PySide6/QtWidgets.abi3.so",
            # Rocky 9's default GNOME session is Wayland, so Qt's Wayland platform is not optional.
            "lib/libQt6WaylandClient.so.6.5.3", "lib/libQt6WlShellIntegration.so.6.5.3",
            "plugins/Qt/platforms/libqwayland-egl.so"]
    for glob, _ in ignores:
        assert not [p for p in core if fnmatch.fnmatchcase(p, glob)], glob


def test_real_ignore_list_lets_only_rvio_sw_miss_osmesa():
    # rvio_sw uses the machine's own OSMesa (matched to its Mesa); nothing else may miss it.
    ignores = read_ignores(ROOT / ".github/release/linux-ldd-ignore.txt")
    missing = {"libOSMesa.so.8": ["bin/rvio_sw.bin", "bin/rvio.bin"], "libGL.so.1": ["bin/rvio_sw.bin"]}
    errors, warnings = classify(missing, set(), ignores)
    assert warnings == {"libOSMesa.so.8": ["bin/rvio_sw.bin"]}
    assert errors == {"libOSMesa.so.8": ["bin/rvio.bin"], "libGL.so.1": ["bin/rvio_sw.bin"]}
