#!/usr/bin/env python3
"""Release metadata for the studio release workflow.

`version` computes the package version from the git ref and the tagged CMakeLists.txt.
`notes` renders the GitHub Release body.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

TAG_RE = re.compile(r"^studio-v(\d+\.\d+\.\d+)-(\d+)$")
_VERSION_PARTS = ("RV_MAJOR_VERSION", "RV_MINOR_VERSION", "RV_REVISION_NUMBER")

# Build matrix facts shown in the release notes (spec: Global Constraints).
QT_VERSION = "6.5.3"
PYTHON_VERSION = "3.11"
VFX_PLATFORM = "CY2025"


def upstream_version(cmakelists_text: str) -> str:
    parts = []
    for name in _VERSION_PARTS:
        m = re.search(r'SET\(\s*%s\s+"(\d+)"' % name, cmakelists_text, re.IGNORECASE)
        if not m:
            raise ValueError(f"{name} not found in CMakeLists.txt")
        parts.append(m.group(1))
    return ".".join(parts)


def compute_version(ref_type: str, ref_name: str, sha: str, upstream: str) -> str:
    if ref_type != "tag":
        return f"{upstream}-dev-{sha[:7]}"
    m = TAG_RE.match(ref_name)
    if not m:
        raise ValueError(
            f"Tag '{ref_name}' does not match studio-v<X.Y.Z>-<n> (e.g. studio-v{upstream}-1)"
        )
    if m.group(1) != upstream:
        raise ValueError(
            f"Tag version {m.group(1)} does not match the tagged CMakeLists.txt version {upstream}"
        )
    return ref_name[len("studio-"):]


def render_notes(
    version: str, upstream: str, upstream_branch: str, sha: str, patches: list[str], *,
    macos_min: str, bigsur_floor: bool = True,
) -> str:
    patch_lines = "\n".join(f"- `{p}`" for p in patches) if patches else ""
    patch_section = (
        f"Build-time patches:\n\n{patch_lines}" if patches else "Build-time patches: none"
    )
    macos_line = (
        f"Runs on macOS {macos_min}{' (Big Sur)' if macos_min.split('.')[0] == '11' else ''} and later"
        f" (deployment target {macos_min}), on Intel and Apple Silicon"
        if bigsur_floor
        else f"macOS packages need the build runner's macOS (15); the macOS {macos_min.split('.')[0]} floor is not enabled in this build"
    )
    return f"""# OpenRV {version}

## Build

- Upstream version: {upstream}
- Upstream branch: `{upstream_branch}`
- Commit: `{sha}`
- Qt {QT_VERSION}, Python {PYTHON_VERSION}, VFX platform {VFX_PLATFORM}
- {macos_line}

{patch_section}

## Installing

**macOS:** open the `.dmg` and drag RV to Applications. The app is ad-hoc signed, so the first
launch needs right-click › Open (then Open again). Alternatively run:

    xattr -dr com.apple.quarantine /Applications/RV.app

**Windows:** unzip anywhere and run `bin\\rv.exe`. If SmartScreen warns, click
More info › Run anyway.

Verify downloads against `SHA256SUMS.txt`.

## Video output

- **Blackmagic DeckLink:** install Blackmagic Desktop Video 15.0 or newer on the machine with the card,
  then pick the DeckLink device in RV's Preferences › Video.
- **NDI:** works without installing anything else. Macs use NDI 5.6.1 so they keep running on
  macOS 11; NDI 6 receivers accept it.
- NDI® is a registered trademark of Vizrt NDI AB. https://ndi.video/
"""


def _write_outputs(pairs: dict[str, str]) -> None:
    for k, v in pairs.items():
        print(f"{k}={v}")
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            for k, v in pairs.items():
                f.write(f"{k}={v}\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    pv = sub.add_parser("version")
    pv.add_argument("--ref-type", required=True)
    pv.add_argument("--ref-name", required=True)
    pv.add_argument("--sha", required=True)
    pv.add_argument("--cmakelists", required=True, type=Path)

    pn = sub.add_parser("notes")
    pn.add_argument("--version", required=True)
    pn.add_argument("--upstream-version", required=True)
    pn.add_argument("--upstream-branch", required=True)
    pn.add_argument("--sha", required=True)
    pn.add_argument("--patch-dir", required=True, type=Path)
    pn.add_argument("--out", required=True, type=Path)
    pn.add_argument("--bigsur-floor", choices=["true", "false"], default="true")
    pn.add_argument("--macos-min", required=True, help="the workflow's MACOS_MIN_VERSION")

    args = parser.parse_args(argv)
    try:
        if args.cmd == "version":
            upstream = upstream_version(args.cmakelists.read_text(encoding="utf-8"))
            version = compute_version(args.ref_type, args.ref_name, args.sha, upstream)
            _write_outputs({"version": version, "upstream_version": upstream})
        else:
            patches = sorted(p.name for p in args.patch_dir.glob("*.patch"))
            notes = render_notes(
                args.version, args.upstream_version, args.upstream_branch, args.sha, patches,
                macos_min=args.macos_min, bigsur_floor=args.bigsur_floor == "true",
            )
            args.out.write_text(notes, encoding="utf-8")
    except ValueError as e:
        print(f"::error::{e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
