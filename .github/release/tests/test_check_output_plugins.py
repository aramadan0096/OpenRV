import os
from pathlib import Path

import pytest

from check_output_plugins import main, missing_items, ndi_minos_errors


def _tree(root: Path, files: list[str]) -> Path:
    for rel in files:
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")
    return root


WIN_FULL = ["plugins/Output/NDI.dll", "plugins/Output/BlackMagicDevices.dll", "bin/Processing.NDI.Lib.x64.dll"]
MAC_FULL = ["PlugIns/Output/NDI.dylib", "PlugIns/Output/BlackMagicDevices.so", "lib/libndi.dylib"]
LINUX_FULL = ["plugins/Output/NDI.so", "plugins/Output/BlackMagicDevices.so", "lib/libndi.so.6"]


def test_windows_complete_tree_passes(tmp_path):
    assert missing_items(_tree(tmp_path, WIN_FULL), "windows", require_decklink=True) == []


def test_macos_complete_tree_passes(tmp_path):
    assert missing_items(_tree(tmp_path, MAC_FULL), "macos", require_decklink=True) == []


def test_missing_ndi_plugin_is_reported(tmp_path):
    root = _tree(tmp_path, [f for f in WIN_FULL if not f.endswith("/NDI.dll")])
    missing = missing_items(root, "windows", require_decklink=True)
    assert len(missing) == 1 and "NDI" in missing[0]


def test_missing_ndi_runtime_is_reported(tmp_path):
    root = _tree(tmp_path, [f for f in MAC_FULL if not f.endswith("libndi.dylib")])
    missing = missing_items(root, "macos", require_decklink=True)
    assert len(missing) == 1 and "libndi.dylib" in missing[0]


def test_decklink_only_required_when_asked(tmp_path):
    root = _tree(tmp_path, [f for f in WIN_FULL if "BlackMagic" not in f])
    assert missing_items(root, "windows", require_decklink=False) == []
    missing = missing_items(root, "windows", require_decklink=True)
    assert len(missing) == 1 and "BlackMagicDevices" in missing[0]


def test_import_library_is_not_a_plugin(tmp_path):
    root = _tree(tmp_path, ["plugins/Output/NDI.lib", "bin/Processing.NDI.Lib.x64.dll"])
    missing = missing_items(root, "windows", require_decklink=False)
    assert len(missing) == 1 and "NDI" in missing[0]


def test_ndi_minos_ok(fixtures_dir):
    assert ndi_minos_errors((fixtures_dir / "otool_thin_ok.txt").read_text(), "11.0") == []


def test_ndi_minos_too_new(fixtures_dir):
    errs = ndi_minos_errors((fixtures_dir / "otool_fat_mixed.txt").read_text(), "11.0")
    assert len(errs) == 1 and "15.0" in errs[0]


def test_cli_missing_root_exits_2(tmp_path):
    assert main(["--root", str(tmp_path / "nope"), "--platform", "windows"]) == 2


def test_cli_reports_and_exits_1(tmp_path, capsys):
    root = _tree(tmp_path, ["bin/Processing.NDI.Lib.x64.dll"])
    assert main(["--root", str(root), "--platform", "windows"]) == 1
    assert "::error::" in capsys.readouterr().out


def test_cli_passes_complete_tree(tmp_path, capsys):
    root = _tree(tmp_path, WIN_FULL)
    assert main(["--root", str(root), "--platform", "windows", "--require-decklink"]) == 0
    assert "::error::" not in capsys.readouterr().out


def test_linux_complete_tree_passes(tmp_path):
    assert missing_items(_tree(tmp_path, LINUX_FULL), "linux", require_decklink=True) == []


def test_linux_missing_ndi_runtime_is_reported(tmp_path):
    root = _tree(tmp_path, [f for f in LINUX_FULL if "libndi" not in f])
    missing = missing_items(root, "linux", require_decklink=True)
    assert len(missing) == 1 and "libndi.so" in missing[0]


@pytest.mark.skipif(os.name == "nt", reason="case-insensitive filesystem; prepare runs this on Linux")
def test_linux_plugins_dir_is_lowercase(tmp_path):
    root = _tree(tmp_path, ["PlugIns/Output/NDI.so", "PlugIns/Output/BlackMagicDevices.so", "lib/libndi.so.6"])
    missing = missing_items(root, "linux", require_decklink=True)
    assert len(missing) == 2 and all("plugins/Output" in m for m in missing)


def test_cli_linux_passes_complete_tree(tmp_path, capsys):
    assert main(["--root", str(_tree(tmp_path, LINUX_FULL)), "--platform", "linux", "--require-decklink"]) == 0
    assert "NDI, BlackMagicDevices" in capsys.readouterr().out
