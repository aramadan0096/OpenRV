"""Fails the build job if the installed RV lacks an output plugin the studio ships, or NDI's runtime.

Upstream builds the NDI and BlackMagicDevices (DeckLink) output plugins only when it finds their
SDKs, and otherwise just warns, so a broken SDK install would ship a package without them.
On macOS it also reads the minimum macOS of the bundled libndi.dylib: the library is prebuilt by
NDI, so it can break the Big Sur floor before stage 2 checks RV's own binaries.

Usage: check_output_plugins.py --root _install --platform windows|linux [--require-decklink]
       check_output_plugins.py --root _install/RV.app/Contents --platform macos
                               [--require-decklink] [--max-minos 11.0]
Exit: 0 all present; 1 something missing or libndi too new; 2 --root not found.
"""
import argparse
import sys
from pathlib import Path
from typing import List, Optional

from verify_macos import _run, check_info, parse_otool_l

LAYOUT = {
    "windows": {"plugins": "plugins/Output", "ndi_runtime": "bin/Processing.NDI.Lib.x64.dll"},
    "macos": {"plugins": "PlugIns/Output", "ndi_runtime": "lib/libndi.dylib"},
    # Linux keeps upstream's legacy lowercase plugins dir; libndi carries its version in the name.
    "linux": {"plugins": "plugins/Output", "ndi_runtime": "lib/libndi.so*"},
}
PLUGIN_SUFFIXES = {"windows": (".dll",), "macos": (".dylib", ".so"), "linux": (".so",)}


def missing_items(root: Path, platform: str, require_decklink: bool) -> List[str]:
    layout = LAYOUT[platform]
    plugins = ["NDI"] + (["BlackMagicDevices"] if require_decklink else [])
    missing = [
        f"{name} output plugin ({layout['plugins']}/{name}{'|'.join(PLUGIN_SUFFIXES[platform])})"
        for name in plugins
        if not any((root / layout["plugins"] / f"{name}{s}").is_file() for s in PLUGIN_SUFFIXES[platform])
    ]
    if not any(p.is_file() for p in root.glob(layout["ndi_runtime"])):
        missing.append(f"NDI runtime library ({layout['ndi_runtime']})")
    return missing


def ndi_minos_errors(otool_text: str, max_minos: str) -> List[str]:
    return check_info(LAYOUT["macos"]["ndi_runtime"], parse_otool_l(otool_text), max_minos, [])


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--platform", choices=sorted(LAYOUT), required=True)
    ap.add_argument("--require-decklink", action="store_true")
    ap.add_argument("--max-minos", help="macOS only: highest minimum macOS libndi.dylib may declare")
    args = ap.parse_args(argv)

    if not args.root.is_dir():
        print(f"::error::Installed RV not found at {args.root}")
        return 2
    errors = [f"The installed RV lacks the {m}" for m in missing_items(args.root, args.platform, args.require_decklink)]
    ndi = args.root / LAYOUT[args.platform]["ndi_runtime"]
    if args.platform == "macos" and args.max_minos and ndi.is_file():
        otool = _run(["otool", "-arch", "all", "-l", str(ndi)])
        if otool.returncode != 0:
            errors.append(f"otool failed on {ndi}: {otool.stderr.strip()}")
        else:
            errors += ndi_minos_errors(otool.stdout, args.max_minos)
    for e in errors:
        print(f"::error::{e}")
    if errors:
        return 1
    print("Output plugins present: NDI" + (", BlackMagicDevices" if args.require_decklink else "")
          + f"; NDI runtime: {LAYOUT[args.platform]['ndi_runtime']}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
