import os
import stat
import tarfile
from pathlib import Path

import pytest

from package_linux import _never_bundle, bundle_libs, main, make_tarball, read_list

posix_only = pytest.mark.skipif(os.name == "nt", reason="needs symlinks and exec bits; prepare runs this on Linux")


@posix_only
def test_tarball_keeps_symlinks_and_modes(tmp_path):
    inst = tmp_path / "_install"
    (inst / "bin").mkdir(parents=True)
    (inst / "lib").mkdir()
    rvbin = inst / "bin/rv.bin"
    rvbin.write_text("elf")
    rvbin.chmod(0o755)
    (inst / "lib/libx.so.1.2").write_text("lib")
    os.symlink("libx.so.1.2", inst / "lib/libx.so.1")
    tgz = make_tarball(inst, "v4.1.0-1", tmp_path / "dist")
    assert tgz.name == "OpenRV-v4.1.0-1-linux-rocky9-x86_64.tar.gz"
    with tarfile.open(tgz) as tf:
        names = tf.getnames()
        assert all(n == "OpenRV-v4.1.0-1" or n.startswith("OpenRV-v4.1.0-1/") for n in names)
        assert stat.S_IMODE(tf.getmember("OpenRV-v4.1.0-1/bin/rv.bin").mode) == 0o755
        link = tf.getmember("OpenRV-v4.1.0-1/lib/libx.so.1")
        assert link.issym() and link.linkname == "libx.so.1.2"


@posix_only
def test_bundle_copies_resolved_file_under_soname(tmp_path):
    search = tmp_path / "usr-lib64"
    search.mkdir()
    (search / "libxcb-cursor.so.0.0.0").write_text("data")
    os.symlink("libxcb-cursor.so.0.0.0", search / "libxcb-cursor.so.0")
    inst = tmp_path / "_install"
    assert bundle_libs(inst, ["libxcb-cursor.so.0"], [search]) == ["libxcb-cursor.so.0"]
    copied = inst / "lib/libxcb-cursor.so.0"
    assert copied.is_file() and not copied.is_symlink() and copied.read_text() == "data"


@pytest.mark.parametrize("name", ["libGL.so.1", "libEGL.so.1", "libX11.so.6", "libxcb.so.1", "libc.so.6",
                                  "ld-linux-x86-64.so.2", "libGLX_mesa.so.0", "libdrm.so.2",
                                  # Mesa's OSMesa and its LLVM must match the machine's Mesa: a copy from
                                  # the build image's newer Mesa crashed rvio_sw on Rocky 9.0.
                                  "libOSMesa.so.8", "libLLVM.so.22.1", "libLLVM-17.so"])
def test_bundle_refuses_driver_libs(tmp_path, name):
    (tmp_path / name).write_bytes(b"x")  # present, so only the refusal can raise
    with pytest.raises(ValueError, match="Never bundle.*" + name.replace(".", r"\.")):
        bundle_libs(tmp_path / "install", [name], [tmp_path])


def test_bundle_allows_xcb_util_libs(tmp_path):
    (tmp_path / "libxcb-cursor.so.0").write_text("x")
    assert bundle_libs(tmp_path / "inst", ["libxcb-cursor.so.0"], [tmp_path]) == ["libxcb-cursor.so.0"]


def test_bundle_missing_soname_fails(tmp_path):
    with pytest.raises(ValueError, match="libnope.so.1"):
        bundle_libs(tmp_path / "inst", ["libnope.so.1"], [tmp_path])


def test_read_list_skips_comments_and_blanks(tmp_path):
    f = tmp_path / "list.txt"
    f.write_text("# header\n\nlibA.so.1\n  libB.so.2  # why\n")
    assert read_list(f) == ["libA.so.1", "libB.so.2"]


def test_cli_bundles_then_packs(tmp_path, capsys):
    inst = tmp_path / "_install"
    (inst / "bin").mkdir(parents=True)
    (inst / "bin/rv").write_text("x")
    search = tmp_path / "sys"
    search.mkdir()
    (search / "libxcb-cursor.so.0").write_text("x")
    lst = tmp_path / "bundle.txt"
    lst.write_text("# bundled\nlibxcb-cursor.so.0\n")
    rc = main(["--install-dir", str(inst), "--version", "v4.1.0-1", "--out", str(tmp_path / "dist"),
               "--bundle-list", str(lst), "--search-dir", str(search)])
    assert rc == 0
    with tarfile.open(tmp_path / "dist/OpenRV-v4.1.0-1-linux-rocky9-x86_64.tar.gz") as tf:
        assert "OpenRV-v4.1.0-1/lib/libxcb-cursor.so.0" in tf.getnames()
    assert "Bundled libxcb-cursor.so.0" in capsys.readouterr().out


def test_cli_refused_lib_exits_1(tmp_path, capsys):
    inst = tmp_path / "_install"
    inst.mkdir()
    lst = tmp_path / "bundle.txt"
    lst.write_text("libGL.so.1\n")
    rc = main(["--install-dir", str(inst), "--version", "v", "--out", str(tmp_path / "d"),
               "--bundle-list", str(lst), "--search-dir", str(tmp_path)])
    assert rc == 1 and "::error::" in capsys.readouterr().out


def test_real_bundle_list_carries_xcb_cursor_and_nothing_refused():
    # Rocky 9.0 has xcb-util-cursor only in EPEL.
    names = read_list(Path(__file__).resolve().parents[3] / ".github/release/linux-bundled-libs.txt")
    assert "libxcb-cursor.so.0" in names
    assert not [n for n in names if _never_bundle(n)]
    assert not [n for n in names if _never_bundle(n)]
