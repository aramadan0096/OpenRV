import re
from pathlib import Path

SCRIPT = (Path(__file__).resolve().parents[1] / "build-bigsur-deps.sh").read_text(encoding="utf-8")


def test_every_download_retries_all_errors():
    curls = [ln for ln in SCRIPT.splitlines() if re.match(r"\s*curl\s", ln)]
    assert curls and all("--retry-all-errors" in ln for ln in curls)
