"""Fails the build job if the FFmpeg it built lacks a codec release-options.cmake turns on.

FFmpeg's configure silently drops a codec whose dependencies are disabled (e.g. the vp9 decoder
without the vp9 parser), so the enable lists alone prove nothing. This reads FFmpeg's generated
config_components.h. Hardware codecs (cuvid, qsv, vaapi, AudioToolbox, MediaFoundation, ...)
are not required: FFmpeg builds them only where it finds their libraries.

Usage: check_ffmpeg_codecs.py --build-dir _build
Exit: 0 all present; 1 some missing; 2 header not found.
"""
import argparse
import re
import sys
from pathlib import Path
from typing import List, Optional

REQUIRED_DECODERS = (
    "aac", "aac_fixed", "aac_latm", "ac3", "ac3_fixed", "eac3", "bink", "binkaudio_dct",
    "binkaudio_rdft", "dnxhd", "dvvideo", "hevc", "mpeg2video", "prores", "prores_raw", "qtrle",
    "svq1", "svq3", "vp9",
)
REQUIRED_ENCODERS = ("aac", "dnxhd", "dvvideo", "prores", "prores_aw", "prores_ks", "qtrle")

HEADER = Path("RV_DEPS_FFMPEG/src/config_components.h")


def find_header(build_dir: Path) -> Optional[Path]:
    path = build_dir / HEADER
    return path if path.is_file() else None


def missing_codecs(header_text: str) -> List[str]:
    on = set(re.findall(r"^#define CONFIG_(\w+) 1\s*$", header_text, re.M))
    missing = [f"{n} decoder" for n in REQUIRED_DECODERS if f"{n.upper()}_DECODER" not in on]
    missing += [f"{n} encoder" for n in REQUIRED_ENCODERS if f"{n.upper()}_ENCODER" not in on]
    return missing


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--build-dir", type=Path, required=True)
    args = ap.parse_args(argv)

    header = find_header(args.build_dir)
    if header is None:
        print(f"::error::FFmpeg's {HEADER.name} not found under {args.build_dir / HEADER.parent}")
        return 2
    missing = missing_codecs(header.read_text(encoding="utf-8", errors="replace"))
    if missing:
        print(f"::error::The built FFmpeg lacks: {', '.join(missing)}")
        return 1
    print("FFmpeg has every required codec. Decoders: " + ", ".join(REQUIRED_DECODERS)
          + ". Encoders: " + ", ".join(REQUIRED_ENCODERS) + ".")
    return 0


if __name__ == "__main__":
    sys.exit(main())
