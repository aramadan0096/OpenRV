# Initial CMake cache for studio release builds, passed to "cmake -C" by the build actions
# (see patches/0002) through the workflow's RV_CMAKE_INITIAL_CACHE.
#
# Turns on every FFmpeg codec upstream turns off by default, in both places it does so:
#  - cmake/dependencies/ffmpeg.cmake passes --disable-decoder/--disable-encoder to FFmpeg;
#  - src/lib/image/mio_ffmpeg/init.cpp refuses some codecs at runtime (hevc, mpeg2video, svq1/3,
#    prores variants) unless they are named in the decoder list below.
# Patch 0003 keeps FFmpeg's vp9 parser, without which FFmpeg silently drops the vp9 decoder.
# The studio decided (2026-12-11) to ship these in its public releases; see README "Codecs".
# tests/test_release_options.py fails if upstream adds a codec that is missing here, and the
# workflow's check_ffmpeg_codecs.py step fails if the built FFmpeg lacks one.
#
# Changing this file changes the macOS dependency cache key, so FFmpeg is rebuilt.

SET(RV_FFMPEG_NON_FREE_DECODERS_TO_ENABLE
    "aac;aac_at;aac_fixed;aac_latm;ac3;ac3_fixed;eac3;bink;binkaudio_dct;binkaudio_rdft;dnxhd;dvvideo;prores;prores_raw;qtrle;vp9;vp9_cuvid;vp9_mediacodec;vp9_qsv;vp9_rkmpp;vp9_v4l2m2m;hevc;mpeg2video;prores_aw;prores_ks;prores_lgpl;svq1;svq3"
    CACHE STRING "Non-free FFmpeg decoders to enable"
)

SET(RV_FFMPEG_NON_FREE_ENCODERS_TO_ENABLE
    "aac;aac_mf;dnxhd;dvvideo;prores;qtrle;vp9_qsv;vp9_vaapi"
    CACHE STRING "Non-free FFmpeg encoders to enable"
)

# Apple's ProRes SDK (Windows). fetch-prores-sdk.sh downloads it from the PRORES_SDK_URL secret
# and exports its path; without the secret, ProRes is decoded by FFmpeg's own decoder.
IF(NOT "$ENV{RV_PRORES_SDK_ZIP}" STREQUAL "")
  SET(RV_DEPS_APPLE_PRORES_SDK_ZIP_PATH
      "$ENV{RV_PRORES_SDK_ZIP}"
      CACHE STRING "Path to ProRes SDK from Apple"
  )
ENDIF()

# Blackmagic's DeckLink SDK (all platforms). fetch-decklink-sdk.sh downloads it from the
# DECKLINK_SDK_URL secret and exports its path; upstream's bmd.cmake then builds BlackMagicDevices.
IF(NOT "$ENV{RV_DECKLINK_SDK_ZIP}" STREQUAL "")
  SET(RV_DEPS_BMD_DECKLINK_SDK_ZIP_PATH
      "$ENV{RV_DECKLINK_SDK_ZIP}"
      CACHE STRING "Path to Blackmagic Decklink SDK (zip)"
  )
ENDIF()
