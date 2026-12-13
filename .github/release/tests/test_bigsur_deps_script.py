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


def test_pc_fold_keeps_an_empty_libs_private_on_its_line():
    """tk.pc has an empty Libs.private; \\s* matched the newline and folded "Cflags: ..." into Libs."""
    import re

    body = SCRIPT.split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
    pattern = re.search(r're\.search\(r"(.+?)", text, re\.M\)', body).group(1)
    pc = "Libs: -L/p/lib -ltk8.6\nLibs.private: \nCflags: -I/p/include\n"
    m = re.search(pattern, pc, re.M)
    assert m and m.group(1) == ""
