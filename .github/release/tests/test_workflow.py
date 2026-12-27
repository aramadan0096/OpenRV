import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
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


def test_publish_input_is_an_unticked_boolean():
    i = ON["workflow_dispatch"]["inputs"]["publish"]
    assert i["type"] == "boolean" and i["default"] is False


def test_prepare_plans_release_from_button_and_tags():
    run = next(s for s in _steps("prepare") if s.get("id") == "meta")["run"]
    for flag in ('--event-name "$GITHUB_EVENT_NAME"', "--publish", "--default-branch", "--tags-file"):
        assert flag in run
    assert "inputs.publish" in str(_steps("prepare"))
    assert "default_branch" in str(_steps("prepare"))
    outs = WF["jobs"]["prepare"]["outputs"]
    assert outs["tag"] == "${{ steps.meta.outputs.tag }}" and outs["publish"] == "${{ steps.meta.outputs.publish }}"


def test_publish_runs_on_plan_and_tags_built_commit():
    p = WF["jobs"]["publish"]
    assert p["if"] == "needs.prepare.outputs.publish == 'true'"
    assert p["permissions"] == {"contents": "write"}
    rel = next(s for s in p["steps"] if s.get("uses", "").startswith("softprops/action-gh-release@"))
    assert rel["with"]["tag_name"] == "${{ needs.prepare.outputs.tag }}"
    assert rel["with"]["target_commitish"] == "${{ github.sha }}"
    assert rel["with"]["overwrite_files"] is True


def _tag_guard():
    return next(s for s in WF["jobs"]["publish"]["steps"] if "GITHUB_SHA" in s.get("run", "") and "TAG" in s.get("run", ""))


def test_publish_guards_existing_tag_before_release():
    steps = WF["jobs"]["publish"]["steps"]
    rel = next(i for i, s in enumerate(steps) if s.get("uses", "").startswith("softprops/action-gh-release@"))
    assert steps.index(_tag_guard()) < rel
    assert _tag_guard()["env"]["TAG"] == "${{ needs.prepare.outputs.tag }}"


def _git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.mark.parametrize("case", ["absent", "same", "other", "unreachable"])
def test_tag_guard_script(tmp_path, case):
    """Runs the guard against a scratch origin: a tag on another commit must stop the release."""
    origin, work = tmp_path / "origin", tmp_path / "work"
    _git(tmp_path, "init", "-q", "--bare", str(origin))
    _git(tmp_path, "init", "-q", str(work))
    for name in ("user.email", "user.name"):
        _git(work, "config", name, "t")
    _git(work, "commit", "-q", "--allow-empty", "-m", "a")
    built = _git(work, "rev-parse", "HEAD")
    _git(work, "commit", "-q", "--allow-empty", "-m", "b")
    other = _git(work, "rev-parse", "HEAD")
    _git(work, "remote", "add", "origin", origin.as_uri())
    _git(work, "push", "-q", "origin", "HEAD:refs/heads/main")
    if case != "absent":
        _git(work, "tag", "studio-v4.1.0-2", built if case == "same" else other)
        _git(work, "push", "-q", "origin", "refs/tags/studio-v4.1.0-2")
        _git(work, "tag", "-d", "studio-v4.1.0-2")
    _git(work, "checkout", "-q", built)
    if case == "unreachable":  # a network or auth failure must not read as "tag is free"
        _git(work, "remote", "set-url", "origin", (tmp_path / "gone").as_uri())
    env = {**os.environ, "TAG": "studio-v4.1.0-2", "GITHUB_SHA": built}
    res = subprocess.run([shutil.which("bash"), "-e", "-o", "pipefail", "-c", _tag_guard()["run"]], cwd=work,
                         env=env, capture_output=True, text=True)
    assert (res.returncode != 0) == (case in ("other", "unreachable")), res.stdout + res.stderr
    if case in ("other", "unreachable"):
        assert "::error::" in res.stdout


def test_decklink_fetch_knows_release_builds():
    for job in ("windows", "macos", "linux"):
        s = next(s for s in _steps(job) if "fetch-decklink-sdk.sh" in s.get("run", ""))
        assert s["env"]["RELEASE_BUILD"] == "${{ needs.prepare.outputs.publish }}"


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


def test_macos_checkout_depth_lets_paths_filter_diff():
    """paths-filter on dispatch diffs HEAD~1..HEAD; a depth-1 clone marks every file changed and skips the cache."""
    co = next(s for s in _steps("macos") if s.get("uses", "").startswith("actions/checkout@"))
    assert co["with"]["fetch-depth"] == 2


def test_build_jobs_do_not_leak_generic_env_into_build():
    for job in ("windows", "macos", "linux"):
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
    for job, build_ref in (("windows", "./.github/actions/build-windows"), ("macos", "./.github/actions/build-macos"),
                           ("linux", "./.github/actions/build-linux")):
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
    ref = {"windows": "./.github/actions/build-windows", "macos": "./.github/actions/build-macos",
           "linux": "./.github/actions/build-linux"}[job]
    return next(s for s in _steps(job) if s.get("uses") == ref)


def test_decklink_secret_only_reaches_its_fetch_steps():
    for job in ("windows", "macos", "linux"):
        steps = _steps(job)
        fetch = _step(job, "fetch-decklink-sdk.sh")
        assert fetch["env"] == {
            "DECKLINK_SDK_URL": "${{ secrets.DECKLINK_SDK_URL }}",
            "DECKLINK_SDK_VERSION": "${{ vars.DECKLINK_SDK_VERSION }}",
            "DECKLINK_SDK_SHA256": "${{ vars.DECKLINK_SDK_SHA256 }}",
            "RELEASE_BUILD": "${{ needs.prepare.outputs.publish }}",
        }, job
        assert '"$RUNNER_TEMP/decklink-sdk"' in fetch["run"]
        assert steps.index(_step(job, "apply_patches.py")) < steps.index(fetch) < steps.index(_build(job)), job
    raw = (ROOT / ".github/workflows/release-builds.yml").read_text(encoding="utf-8")
    assert raw.count("secrets.DECKLINK_SDK_URL") == 3 and raw.count("secrets.") == 4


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
    for job, root in (("windows", "--root _install "), ("macos", "--root _install/RV.app/Contents "),
                      ("linux", "--root _install ")):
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
    assert "--platform linux" in _step("linux", "check_output_plugins.py")["run"]


def test_linux_job_matches_upstream_rocky9():
    j = WF["jobs"]["linux"]
    assert j["runs-on"] == "ubuntu-latest" and j["timeout-minutes"] == 360 and j["needs"] == "prepare"
    assert j["container"]["image"] == "amd64/rockylinux:9"
    assert j["container"]["env"]["PATH"] == "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
    assert "/opt/hostedtoolcache:/github/home/hostedtoolcache" in j["container"]["volumes"]
    b = _build("linux")["with"]
    assert (b["rocky-version"], b["build-type"], b["qt-version"], b["cmake-version"], b["python-version"],
            b["vfx-platform"], b["extra_repo"]) == ("9", "Release", "6.5.3", "3.31.6", "3.11.8", "CY2025", "crb")


def test_linux_applies_shared_then_linux_patches_before_build():
    steps = _steps("linux")
    run = _step("linux", "apply_patches.py")["run"]
    assert run.index(".github/release/patches ") < run.index(".github/release/patches-linux")
    git = _step("linux", "dnf install -y git")
    assert steps.index(git) < steps.index(_step("linux", "apply_patches.py")) < steps.index(_build("linux"))


def test_linux_sets_initial_cache_from_container_workspace():
    # ${{ github.workspace }} is the runner's path, not the path inside the container.
    s = _step("linux", "RV_CMAKE_INITIAL_CACHE=")
    assert "RV_CMAKE_INITIAL_CACHE=$GITHUB_WORKSPACE/.github/release/release-options.cmake" in s["run"]
    assert '>> "$GITHUB_ENV"' in s["run"]
    assert _steps("linux").index(s) < _steps("linux").index(_build("linux"))


def test_linux_installs_ndi_and_packages_after_checks():
    steps = _steps("linux")
    ndi = _step("linux", "install-ndi-sdk-linux.sh")
    assert '"$RUNNER_TEMP/ndi-sdk"' in ndi["run"] and steps.index(ndi) < steps.index(_build("linux"))
    pkg = _step("linux", "package_linux.py")
    assert "--bundle-list .github/release/linux-bundled-libs.txt" in pkg["run"]
    assert steps.index(_step("linux", "check_output_plugins.py")) < steps.index(pkg)
    up = next(s for s in steps if s.get("uses", "").startswith("actions/upload-artifact@"))
    assert up["with"]["name"] == "pkg-linux-x86_64" and steps.index(pkg) < steps.index(up)


def test_linux_smoke_runs_on_rocky_9_0_vault_without_epel():
    j = WF["jobs"]["linux-smoke"]
    assert set(j["needs"]) == {"prepare", "linux"} and j["container"]["image"] == "rockylinux/rockylinux:9.0"
    text = str(j["steps"])
    assert "dl.rockylinux.org/vault/rocky/9.0" in text
    assert "epel" not in text.lower() and "crb" not in text.lower() and "powertools" not in text.lower()
    dl = next(s for s in j["steps"] if s.get("uses", "").startswith("actions/download-artifact@"))
    assert dl["with"]["name"] == "pkg-linux-x86_64"
    install = _step("linux-smoke", "linux-runtime-packages.txt")
    smoke = _step("linux-smoke", "smoke_linux.py")
    assert j["steps"].index(dl) < j["steps"].index(smoke) and j["steps"].index(install) < j["steps"].index(smoke)


def test_publish_needs_linux_and_its_gate():
    assert set(WF["jobs"]["publish"]["needs"]) == {"prepare", "windows", "macos", "linux", "linux-smoke"}


def test_notes_list_linux_patches_and_packages():
    notes = next(s for s in _steps("publish") if "release_meta.py notes" in s.get("run", ""))
    assert "--patch-dir .github/release/patches .github/release/patches-linux" in notes["run"]
    assert "--linux-packages-file .github/release/linux-runtime-packages.txt" in notes["run"]


def _run_with_stub_dnf(tmp_path, script, files):
    """Runs a step's script in a scratch checkout with dnf stubbed out; returns the dnf calls."""
    for rel, text in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text, encoding="utf-8")
    stub = 'dnf() { echo "dnf $*" >> dnf-calls.txt; }\n'
    res = subprocess.run([shutil.which("bash"), "-e", "-o", "pipefail", "-c", stub + script], cwd=tmp_path,
                         capture_output=True, text=True)
    calls = tmp_path / "dnf-calls.txt"
    return res, calls.read_text(encoding="utf-8").splitlines() if calls.exists() else []


def test_smoke_install_step_reads_the_list_without_findutils(tmp_path):
    # Rocky 9.0's image has no findutils, so xargs is missing; the list must parse with bash and sed.
    run = _step("linux-smoke", "linux-runtime-packages.txt")["run"]
    assert "xargs" not in run
    lst = (ROOT / ".github/release/linux-runtime-packages.txt").read_text(encoding="utf-8")
    res, calls = _run_with_stub_dnf(tmp_path, run, {".github/release/linux-runtime-packages.txt": lst})
    assert res.returncode == 0, res.stdout + res.stderr
    from package_linux import read_list
    assert calls == ["dnf install -y python3 " + " ".join(read_list(ROOT / ".github/release/linux-runtime-packages.txt"))]


def test_smoke_install_step_fails_on_an_empty_list(tmp_path):
    run = _step("linux-smoke", "linux-runtime-packages.txt")["run"]
    res, calls = _run_with_stub_dnf(tmp_path, run, {".github/release/linux-runtime-packages.txt": "# none\n"})
    assert res.returncode != 0 and "::error::" in res.stdout and calls == []


def test_linux_installs_bundled_libraries_by_soname_before_build(tmp_path):
    # Fails in minutes, not after the 1.5 h build, if no Rocky 9 (EPEL/CRB) package provides one.
    s = _step("linux", "linux-bundled-libs.txt")
    assert _steps("linux").index(s) < _steps("linux").index(_build("linux"))
    lst = "# comment\nlibOSMesa.so.8\n\nlibxcb-cursor.so.0  # trailing\n"
    res, calls = _run_with_stub_dnf(tmp_path, s["run"], {".github/release/linux-bundled-libs.txt": lst})
    assert res.returncode == 0, res.stdout + res.stderr
    assert "dnf config-manager --set-enabled crb" in calls
    assert calls[-1] == "dnf install -y libOSMesa.so.8()(64bit) libxcb-cursor.so.0()(64bit)"
    assert calls.index("dnf config-manager --set-enabled crb") < len(calls) - 1


def test_linux_smoke_passes_the_ignore_list():
    assert "--ignore-list .github/release/linux-ldd-ignore.txt" in _step("linux-smoke", "smoke_linux.py")["run"]


@pytest.mark.parametrize("job", ["prepare", "publish"])
def test_tag_jobs_run_bash_with_pipefail(job):
    # Without shell: bash a job runs `bash -e` (no pipefail): a failed `git ls-remote | sed > tags`
    # left an empty tag list and planned build number 1.
    assert WF["jobs"][job]["defaults"]["run"]["shell"] == "bash"


def test_tag_listing_fails_when_origin_is_unreachable(tmp_path):
    work = tmp_path / "work"
    _git(tmp_path, "init", "-q", str(work))
    _git(work, "remote", "add", "origin", (tmp_path / "gone").as_uri())
    run = _step("prepare", "git ls-remote --tags")["run"]
    res = subprocess.run([shutil.which("bash"), "-e", "-o", "pipefail", "-c", run], cwd=work,
                         env={**os.environ, "RUNNER_TEMP": str(tmp_path)}, capture_output=True, text=True)
    assert res.returncode != 0
