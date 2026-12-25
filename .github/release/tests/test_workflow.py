import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
WF = yaml.safe_load((ROOT / ".github/workflows/release-builds.yml").read_text(encoding="utf-8"))
ON = WF.get("on", WF.get(True))


def _steps(job):
    return WF["jobs"][job]["steps"]


def test_triggers():
    # studio-* (not studio-v*) so a malformed tag like studio-4.1.0 reaches prepare and fails loudly.
    assert ON["push"] == {"tags": ["studio-*"]}
    assert ON["workflow_dispatch"]["inputs"]["skip_deps_cache"]["default"] == "false"


def test_least_privilege():
    assert WF["permissions"] == {"contents": "read"}
    assert all("permissions" not in j for n, j in WF["jobs"].items() if n != "publish")


def test_publish_overwrites_and_is_tag_only():
    p = WF["jobs"]["publish"]
    assert p["permissions"] == {"contents": "write"} and "refs/tags/studio-v" in p["if"]
    assert set(p["needs"]) == {"prepare", "windows", "macos"}
    rel = next(s for s in p["steps"] if s.get("uses", "").startswith("softprops/action-gh-release@"))
    assert rel["with"]["overwrite_files"] is True
    assert rel["with"]["tag_name"] == "${{ github.ref_name }}"


def test_all_actions_pinned():
    for j in WF["jobs"].values():
        for s in j.get("steps", []):
            u = s.get("uses", "")
            if u and not u.startswith("./"):
                assert re.fullmatch(r"[\w.-]+/[\w.-]+(/[\w.-]+)*@[0-9a-f]{40}", u), u


def test_matrix_and_timeouts():
    inc = WF["jobs"]["macos"]["strategy"]["matrix"]["include"]
    assert {(i["os"], i["arch"]) for i in inc} == {("macos-15", "arm64"), ("macos-15-intel", "x86_64")}
    assert WF["jobs"]["macos"]["strategy"]["fail-fast"] is False
    assert WF["jobs"]["windows"]["runs-on"] == "windows-2022"
    assert all(WF["jobs"][j]["timeout-minutes"] == 360 for j in ("windows", "macos"))


def test_build_inputs_match_upstream_ci():
    w = next(s for s in _steps("windows") if s.get("uses") == "./.github/actions/build-windows")["with"]
    assert (w["build-type"], w["qt-version"], w["python-version"], w["cmake-version"], w["vfx-platform"],
            w["msvc-component"], w["msvc-compiler"]) == \
           ("Release", "6.5.3", "3.11", "3.31.6", "CY2025", "14.40.17.10.x86.x64", "14.40.33807")
    m = next(s for s in _steps("macos") if s.get("uses") == "./.github/actions/build-macos")["with"]
    assert (m["build-type"], m["qt-version"], m["qt-version-short"], m["python-version"],
            m["cmake-version"], m["vfx-platform"]) == ("Release", "6.5.3", "6.5", "3.11", "3.31.6", "CY2025")


def test_floor_switch():
    assert WF["env"]["MACOS_MIN_VERSION"] == "11.0"
    assert WF["env"]["BIGSUR_FLOOR"] in ("true", "false")


def test_build_steps_apply_patches_first():
    for job in ("windows", "macos"):
        runs = [s.get("run", "") for s in _steps(job)]
        uses = [s.get("uses", "") for s in _steps(job)]
        patch_idx = next(i for i, r in enumerate(runs) if "apply_patches.py" in r)
        build_idx = next(i for i, u in enumerate(uses) if u.startswith("./.github/actions/build-"))
        assert patch_idx < build_idx, job


def test_macos_failure_paths_keep_reports():
    steps = {s.get("id"): s for s in _steps("macos") if s.get("id")}
    assert steps["build"]["continue-on-error"] is True
    assert steps["verify"]["if"] == "always()" and steps["verify"]["continue-on-error"] is True
    report = next(s for s in _steps("macos") if s.get("uses", "").startswith("actions/upload-artifact@")
                  and "verify" in s["with"]["name"])
    assert report["if"] == "always()"


def test_prepare_sets_up_python_before_pip():
    """ubuntu-latest's system Python is externally managed (PEP 668); pip needs setup-python."""
    steps = _steps("prepare")
    setup = next(i for i, s in enumerate(steps) if s.get("uses", "").startswith("actions/setup-python@"))
    pip = next(i for i, s in enumerate(steps) if "pip install" in s.get("run", ""))
    assert setup < pip


def test_stage1_release_is_prerelease_with_honest_notes():
    p = WF["jobs"]["publish"]
    notes = next(s for s in p["steps"] if "release_meta.py notes" in s.get("run", ""))
    assert '--bigsur-floor "$BIGSUR_FLOOR"' in notes["run"]
    rel = next(s for s in p["steps"] if s.get("uses", "").startswith("softprops/action-gh-release@"))
    assert rel["with"]["prerelease"] == "${{ env.BIGSUR_FLOOR != 'true' }}"


def test_publish_only_on_tag_push_not_dispatch():
    cond = WF["jobs"]["publish"]["if"]
    assert "github.event_name == 'push'" in cond and "refs/tags/studio-v" in cond


def test_macos_checkout_depth_lets_paths_filter_diff():
    """paths-filter on dispatch diffs HEAD~1..HEAD; a depth-1 clone marks every file changed and skips the cache."""
    co = next(s for s in _steps("macos") if s.get("uses", "").startswith("actions/checkout@"))
    assert co["with"]["fetch-depth"] == 2


def test_build_jobs_do_not_leak_generic_env_into_build():
    for job in ("windows", "macos"):
        env = WF["jobs"][job].get("env", {})
        assert not {"VERSION", "ARCH"} & set(env), job


def test_notes_get_floor_from_workflow_env():
    notes = next(s for s in _steps("publish") if "release_meta.py notes" in s.get("run", ""))
    assert '--macos-min "$MACOS_MIN_VERSION"' in notes["run"]


def test_bigsur_deps_cache_key_and_save_on_failure():
    steps = _steps("macos")
    restore = next(s for s in steps if s.get("uses", "").startswith("actions/cache/restore@"))
    save = next(s for s in steps if s.get("uses", "").startswith("actions/cache/save@"))
    key = restore["with"]["key"]
    assert "env.MACOS_MIN_VERSION" in key and "verify_macos.py" in key and "build-bigsur-deps.sh" in key
    assert save["with"]["key"] == key
    assert "always()" in save["if"] and steps.index(save) > steps.index(
        next(s for s in steps if s.get("id") == "build"))


def test_build_jobs_use_release_options():
    for job in ("windows", "macos"):
        assert WF["jobs"][job]["env"]["RV_CMAKE_INITIAL_CACHE"] == \
            "${{ github.workspace }}/.github/release/release-options.cmake", job


def test_prores_sdk_secret_only_reaches_the_fetch_step():
    steps = _steps("windows")
    fetch = next(s for s in steps if "fetch-prores-sdk.sh" in s.get("run", ""))
    assert fetch["env"]["PRORES_SDK_URL"] == "${{ secrets.PRORES_SDK_URL }}"
    assert fetch["env"]["PRORES_SDK_VERSION"] == "${{ vars.PRORES_SDK_VERSION }}"
    patches = next(s for s in steps if "apply_patches.py" in s.get("run", ""))
    build = next(s for s in steps if s.get("uses") == "./.github/actions/build-windows")
    assert steps.index(patches) < steps.index(fetch) < steps.index(build)
    raw = (ROOT / ".github/workflows/release-builds.yml").read_text(encoding="utf-8")
    assert raw.count("secrets.PRORES_SDK_URL") == 1


def test_build_jobs_check_ffmpeg_codecs_after_build():
    for job, build_ref in (("windows", "./.github/actions/build-windows"), ("macos", "./.github/actions/build-macos")):
        steps = _steps(job)
        check = next(s for s in steps if "check_ffmpeg_codecs.py" in s.get("run", ""))
        build = next(s for s in steps if s.get("uses") == build_ref)
        assert steps.index(build) < steps.index(check), job
        assert "--build-dir _build" in check["run"]
    mac_check = next(s for s in _steps("macos") if "check_ffmpeg_codecs.py" in s.get("run", ""))
    assert "steps.build.outcome == 'success'" in mac_check["if"]


def test_macos_drops_unused_sql_drivers_before_verify_and_package():
    steps = _steps("macos")
    drop = next(s for s in steps if s.get("name") == "Drop unused Qt SQL drivers")
    assert drop["if"] == "always()"
    assert "libqsqlodbc.dylib" in drop["run"] and "libqsqlpsql.dylib" in drop["run"]
    verify = next(s for s in steps if s.get("id") == "verify")
    package = next(s for s in steps if "package-macos.sh" in s.get("run", ""))
    assert steps.index(drop) < steps.index(verify) < steps.index(package)


def _step(job, needle, key="run"):
    return next(s for s in _steps(job) if needle in s.get(key, ""))


def _build(job):
    ref = {"windows": "./.github/actions/build-windows", "macos": "./.github/actions/build-macos"}[job]
    return next(s for s in _steps(job) if s.get("uses") == ref)


def test_decklink_secret_only_reaches_its_fetch_steps():
    for job in ("windows", "macos"):
        steps = _steps(job)
        fetch = _step(job, "fetch-decklink-sdk.sh")
        assert fetch["env"] == {
            "DECKLINK_SDK_URL": "${{ secrets.DECKLINK_SDK_URL }}",
            "DECKLINK_SDK_VERSION": "${{ vars.DECKLINK_SDK_VERSION }}",
            "DECKLINK_SDK_SHA256": "${{ vars.DECKLINK_SDK_SHA256 }}",
        }, job
        assert '"$RUNNER_TEMP/decklink-sdk"' in fetch["run"]
        assert steps.index(_step(job, "apply_patches.py")) < steps.index(fetch) < steps.index(_build(job)), job
    raw = (ROOT / ".github/workflows/release-builds.yml").read_text(encoding="utf-8")
    assert raw.count("secrets.DECKLINK_SDK_URL") == 2 and raw.count("secrets.") == 3


def test_ndi_sdk_installed_before_build():
    win = _steps("windows")
    ndi = _step("windows", "NDI%206%20SDK.exe")
    assert ndi["shell"] == "pwsh"
    for switch in ("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-"):
        assert switch in ndi["run"], switch
    assert r"NDI 6 SDK\Bin\x64\Processing.NDI.Lib.x64.dll" in ndi["run"]
    # Start-Process -Wait also waits for anything the installer leaves running, which hung run
    # 51701881452 for 19 minutes; wait for the installer process only, with a limit, and keep its log.
    assert "-Wait" not in ndi["run"]
    assert ".WaitForExit(600000)" in ndi["run"]
    assert "/LOG=" in ndi["run"]
    assert win.index(ndi) < win.index(_build("windows"))

    env = WF["jobs"]["macos"]["env"]
    assert env["NDI_SDK_MAC_URL"] == "https://downloads.ndi.tv/SDK/NDI_SDK_Mac/Install_NDI_SDK_v5_Apple.pkg"
    assert env["NDI_SDK_MAC_SHA256"] == "cf252cad19e4e0477f3a7a1ad23282218559d9e9dc6734f18d50b998b9b15ba8"
    mac = _steps("macos")
    step = _step("macos", "installer -pkg")
    assert "$NDI_SDK_MAC_URL" in step["run"] and "$NDI_SDK_MAC_SHA256" in step["run"]
    assert step["run"].index("shasum -a 256 -c") < step["run"].index("installer -pkg")
    assert mac.index(step) < mac.index(_build("macos"))


def test_build_jobs_check_output_plugins_after_build():
    for job, root in (("windows", "--root _install "), ("macos", "--root _install/RV.app/Contents ")):
        steps = _steps(job)
        check = _step(job, "check_output_plugins.py")
        codecs = _step(job, "check_ffmpeg_codecs.py")
        assert steps.index(_build(job)) < steps.index(codecs) < steps.index(check), job
        assert root in check["run"], job
        assert "${RV_DECKLINK_SDK_ZIP:+--require-decklink}" in check["run"], job
    mac = _step("macos", "check_output_plugins.py")
    assert mac["if"] == "steps.build.outcome == 'success'"
    assert '--max-minos "$MACOS_MIN_VERSION"' in mac["run"] and "--platform macos" in mac["run"]
    assert "--platform windows" in _step("windows", "check_output_plugins.py")["run"]
