import zipfile

from package_windows import CRT_DLLS, ensure_crt, main, make_zip


def _crt(root, name):
    d = root / "x64" / name
    d.mkdir(parents=True)
    for n in CRT_DLLS:
        (d / n).write_text(name)
    return d


def test_ensure_crt_copies_missing(tmp_path):
    b = tmp_path / "bin"
    b.mkdir()
    (b / "msvcp140.dll").write_text("app")
    _crt(tmp_path / "crt", "Microsoft.VC142.CRT")
    _crt(tmp_path / "crt", "Microsoft.VC143.CRT")
    copied = ensure_crt(b, tmp_path / "crt")
    assert "msvcp140.dll" not in copied and "vcruntime140.dll" in copied
    assert (b / "vcruntime140.dll").read_text() == "Microsoft.VC143.CRT"
    assert (b / "msvcp140.dll").read_text() == "app"


def test_ensure_crt_no_root_warns(tmp_path, capsys):
    b = tmp_path / "bin"
    b.mkdir()
    assert ensure_crt(b, None) == []
    assert "::warning::" in capsys.readouterr().out


def test_ensure_crt_missing_root_dir_warns(tmp_path, capsys):
    b = tmp_path / "bin"
    b.mkdir()
    assert ensure_crt(b, tmp_path / "nope") == []
    assert "::warning::" in capsys.readouterr().out


def test_ensure_crt_all_present_is_quiet(tmp_path, capsys):
    b = tmp_path / "bin"
    b.mkdir()
    for n in CRT_DLLS:
        (b / n).write_text("app")
    assert ensure_crt(b, None) == []
    assert "::warning::" not in capsys.readouterr().out


def test_make_zip_layout(tmp_path):
    inst = tmp_path / "_install"
    (inst / "bin").mkdir(parents=True)
    (inst / "bin/rv.exe").write_text("x")
    z = make_zip(inst, "v4.1.0-1", tmp_path / "dist")
    assert z.name == "OpenRV-v4.1.0-1-windows-x86_64.zip"
    assert zipfile.ZipFile(z).namelist() == ["OpenRV-v4.1.0-1/bin/rv.exe"]


def test_cli(tmp_path, capsys):
    inst = tmp_path / "_install"
    (inst / "bin").mkdir(parents=True)
    (inst / "bin/rv.exe").write_text("x")
    _crt(tmp_path / "crt", "Microsoft.VC143.CRT")
    rc = main(["--install-dir", str(inst), "--version", "v1", "--out", str(tmp_path / "dist"),
               "--crt-root", str(tmp_path / "crt")])
    assert rc == 0
    names = zipfile.ZipFile(tmp_path / "dist/OpenRV-v1-windows-x86_64.zip").namelist()
    assert "OpenRV-v1/bin/vcruntime140.dll" in names


def test_cli_missing_install_dir_fails(tmp_path):
    assert main(["--install-dir", str(tmp_path / "nope"), "--version", "v1", "--out", str(tmp_path)]) == 1
