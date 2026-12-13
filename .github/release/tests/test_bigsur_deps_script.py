import re
from pathlib import Path

SCRIPT = (Path(__file__).resolve().parents[1] / "build-bigsur-deps.sh").read_text(encoding="utf-8")


def test_every_download_retries_all_errors():
    curls = [ln for ln in SCRIPT.splitlines() if re.match(r"\s*curl\s", ln)]
    assert curls and all("--retry-all-errors" in ln for ln in curls)


def test_tk_link_flags_come_from_tk_and_are_link_tested():
    """Hand-written framework lists left CPython without _tkinter; its configure test is silent."""
    assert "tkConfig.sh" in SCRIPT and "$TK_LIBS" in SCRIPT
    assert "-framework Cocoa" not in SCRIPT
    assert "Tk_Init" in SCRIPT and "pkg-config --libs tcl tk" in SCRIPT
