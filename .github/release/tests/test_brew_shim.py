import importlib.machinery
import importlib.util
import os
from pathlib import Path

import pytest

SHIM = Path(__file__).resolve().parents[1] / "shim" / "brew"


def _load():
    loader = importlib.machinery.SourceFileLoader("brew_shim", str(SHIM))
    spec = importlib.util.spec_from_loader("brew_shim", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


shim = _load()


@pytest.mark.parametrize("formula", ["readline", "tcl-tk@8", "xz", "python-tk"])
def test_mapped(formula):
    assert shim.route(["--prefix", formula], "/p") == "/p"


@pytest.mark.parametrize("argv", [
    ["--prefix"], ["--prefix", "openssl@3"], ["install", "xz"], ["--prefix", "xz", "--installed"], [],
])
def test_passthrough(argv):
    assert shim.route(argv, "/p") is None


def test_no_prefix_env_passthrough():
    assert shim.route(["--prefix", "xz"], None) is None
    assert shim.route(["--prefix", "xz"], "") is None


def test_find_real_brew_skips_self(tmp_path):
    own = tmp_path / "shim"
    real = tmp_path / "real"
    own.mkdir()
    real.mkdir()
    for d in (own, real):
        p = d / "brew"
        p.write_text("#!/bin/sh\n")
        p.chmod(0o755)
    path_env = os.pathsep.join([str(own), str(tmp_path / "missing"), str(real)])
    assert shim.find_real_brew(path_env, str(own)) == str(real / "brew")


def test_find_real_brew_none(tmp_path):
    with pytest.raises(FileNotFoundError):
        shim.find_real_brew(str(tmp_path), str(tmp_path / "x"))
