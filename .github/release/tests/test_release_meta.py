import pytest

from release_meta import compute_version, main, next_build_number, release_plan, render_notes, upstream_version

CMAKE = (
    'SET(RV_MAJOR_VERSION "4" CACHE STRING "x")\n'
    'SET(RV_MINOR_VERSION "1" CACHE STRING "x")\n'
    'SET(RV_REVISION_NUMBER "0" CACHE STRING "x")\n'
)


def test_upstream_version():
    assert upstream_version(CMAKE) == "4.1.0"


def test_upstream_version_missing_raises():
    with pytest.raises(ValueError):
        upstream_version('SET(RV_MAJOR_VERSION "4")')


def test_tag_version():
    assert compute_version("tag", "studio-v4.1.0-1", "a" * 40, "4.1.0") == "v4.1.0-1"


def test_dispatch_version():
    sha = "1a2b3c4d5e" + "0" * 30
    assert compute_version("branch", "studio/4.1", sha, "4.1.0") == "4.1.0-dev-1a2b3c4"


def test_tag_version_mismatch_fails():
    with pytest.raises(ValueError, match=r"4\.1\.1.*4\.1\.0"):
        compute_version("tag", "studio-v4.1.1-1", "a" * 40, "4.1.0")


@pytest.mark.parametrize("tag", ["studio-4.1.0", "studio-v4.1.0", "v4.1.0", "studio-v4.1-1"])
def test_malformed_tag_fails(tag):
    with pytest.raises(ValueError):
        compute_version("tag", tag, "a" * 40, "4.1.0")


def test_notes_contents():
    n = render_notes("v4.1.0-1", "4.1.0", "RB-4.1.X-VFX2025", "f" * 40, ["0001-fix.patch"], macos_min="11.0")
    for s in [
        "v4.1.0-1", "4.1.0", "RB-4.1.X-VFX2025", "f" * 40, "Qt 6.5.3", "Python 3.11", "CY2025",
        "macOS 11", "0001-fix.patch", "xattr -dr com.apple.quarantine", "More info", "Run anyway",
    ]:
        assert s in n


def test_notes_no_patches():
    assert "Build-time patches: none" in render_notes("v", "4.1.0", "b", "s", [], macos_min="11.0")


def test_cli_version_writes_github_output(tmp_path, monkeypatch):
    out = tmp_path / "out"
    cm = tmp_path / "CMakeLists.txt"
    cm.write_text(CMAKE)
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    rc = main(["version", "--ref-type", "tag", "--ref-name", "studio-v4.1.0-2",
               "--sha", "a" * 40, "--cmakelists", str(cm)])
    assert rc == 0
    text = out.read_text()
    assert "version=v4.1.0-2\n" in text and "upstream_version=4.1.0\n" in text
    assert "publish=false\n" in text and "tag=\n" in text


def test_cli_version_bad_tag_exits_1(tmp_path, capsys):
    cm = tmp_path / "CMakeLists.txt"
    cm.write_text(CMAKE)
    rc = main(["version", "--ref-type", "tag", "--ref-name", "studio-v9.9.9-1",
               "--sha", "a" * 40, "--cmakelists", str(cm)])
    assert rc == 1 and "9.9.9" in capsys.readouterr().out


def test_cli_notes_lists_sorted_patches(tmp_path):
    pd = tmp_path / "patches"
    pd.mkdir()
    (pd / "0002-b.patch").write_text("")
    (pd / "0001-a.patch").write_text("")
    (pd / ".gitkeep").write_text("")
    out = tmp_path / "notes.md"
    rc = main(["notes", "--version", "v4.1.0-1", "--upstream-version", "4.1.0",
               "--upstream-branch", "RB-4.1.X-VFX2025", "--sha", "f" * 40,
               "--patch-dir", str(pd), "--out", str(out), "--macos-min", "11.0"])
    text = out.read_text()
    assert rc == 0 and text.index("0001-a.patch") < text.index("0002-b.patch") and ".gitkeep" not in text


def test_notes_without_floor_do_not_claim_big_sur():
    n = render_notes("v4.1.0-1", "4.1.0", "b", "s", [], macos_min="11.0", bigsur_floor=False)
    assert "Big Sur" not in n.split("## Installing")[0].replace("NOT", "")
    assert "macOS 11 floor is not enabled" in n


def test_cli_notes_floor_flag(tmp_path):
    pd = tmp_path / "p"
    pd.mkdir()
    out = tmp_path / "n.md"
    rc = main(["notes", "--version", "v", "--upstream-version", "4.1.0", "--upstream-branch", "b",
               "--sha", "s", "--patch-dir", str(pd), "--out", str(out), "--bigsur-floor", "false",
               "--macos-min", "11.0"])
    assert rc == 0 and "macOS 11 floor is not enabled" in out.read_text()


def test_notes_use_given_floor_not_a_constant():
    assert "deployment target 12.0" in render_notes("v", "4.1.0", "b", "s", [], macos_min="12.0")


def test_no_duplicated_floor_constant():
    import release_meta
    assert not hasattr(release_meta, "MACOS_MIN")


def test_notes_cover_video_output_and_ndi_notice():
    n = render_notes("v4.1.0-1", "4.1.0", "b", "s", [], macos_min="11.0")
    assert "## Video output" in n
    assert "Blackmagic Desktop Video 15.0 or newer" in n  # RV is built with the 15.0 SDK
    assert "NDI® is a registered trademark of Vizrt NDI AB." in n and "https://ndi.video/" in n
    assert n.index("## Installing") < n.index("## Video output")


def test_next_build_number_empty():
    assert next_build_number([], "4.1.0") == 1


def test_next_build_number_takes_highest_for_this_version():
    tags = ["studio-v4.1.0-1", "studio-v4.1.0-3", "studio-v4.0.2-9", "studio-4.1.0-7", "studio-v4.1.0-x", "v4.1.0"]
    assert next_build_number(tags, "4.1.0") == 4


def test_publish_from_default_branch_plans_next_tag():
    p = release_plan("workflow_dispatch", "branch", "studio/4.1", "abcdef1234", "4.1.0", True, "studio/4.1",
                     ["studio-v4.1.0-1"])
    assert p == {"version": "v4.1.0-2", "tag": "studio-v4.1.0-2", "publish": "true"}


def test_publish_refused_off_default_branch():
    with pytest.raises(ValueError, match="default branch 'studio/4.1'"):
        release_plan("workflow_dispatch", "branch", "feature/x", "abcdef1234", "4.1.0", True, "studio/4.1", [])


def test_publish_refused_on_tag_ref_dispatch():
    with pytest.raises(ValueError):
        release_plan("workflow_dispatch", "tag", "studio-v4.1.0-1", "abcdef1234", "4.1.0", True, "studio/4.1", [])


def test_unticked_dispatch_publishes_nothing():
    p = release_plan("workflow_dispatch", "branch", "studio/4.1", "abcdef1234", "4.1.0", False, "studio/4.1", [])
    assert p == {"version": "4.1.0-dev-abcdef1", "tag": "", "publish": "false"}


def test_unticked_dispatch_on_tag_ref_builds_tag_version_without_publishing():
    p = release_plan("workflow_dispatch", "tag", "studio-v4.1.0-1", "abcdef1234", "4.1.0", False, "studio/4.1", [])
    assert p == {"version": "v4.1.0-1", "tag": "", "publish": "false"}


def test_tag_push_publishes_that_tag():
    p = release_plan("push", "tag", "studio-v4.1.0-2", "abcdef1234", "4.1.0", False, "studio/4.1", [])
    assert p == {"version": "v4.1.0-2", "tag": "studio-v4.1.0-2", "publish": "true"}


def test_cli_version_publish_writes_tag_and_publish(tmp_path, monkeypatch):
    out = tmp_path / "out"
    cm = tmp_path / "CMakeLists.txt"
    cm.write_text(CMAKE)
    tags = tmp_path / "tags.txt"
    tags.write_text("studio-v4.1.0-1\n")
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    rc = main(["version", "--event-name", "workflow_dispatch", "--ref-type", "branch", "--ref-name", "studio/4.1",
               "--sha", "a" * 40, "--cmakelists", str(cm), "--publish", "true",
               "--default-branch", "studio/4.1", "--tags-file", str(tags)])
    assert rc == 0
    text = out.read_text()
    assert "tag=studio-v4.1.0-2\n" in text and "publish=true\n" in text and "version=v4.1.0-2\n" in text


def test_cli_version_publish_off_default_branch_exits_1(tmp_path, capsys):
    cm = tmp_path / "CMakeLists.txt"
    cm.write_text(CMAKE)
    rc = main(["version", "--event-name", "workflow_dispatch", "--ref-type", "branch", "--ref-name", "x",
               "--sha", "a" * 40, "--cmakelists", str(cm), "--publish", "true", "--default-branch", "studio/4.1"])
    assert rc == 1 and "default branch" in capsys.readouterr().out


def test_notes_cover_linux():
    n = render_notes("v4.1.0-1", "4.1.0", "b", "s", [], macos_min="11.0", linux_packages=["tcsh", "mesa-libGL"])
    assert "linux-rocky9-x86_64.tar.gz" in n and "bin/rv" in n and "Rocky, Alma or RHEL 9" in n
    assert "dnf install tcsh mesa-libGL" in n
    assert n.index("## Installing") < n.index("**Linux:**") < n.index("## Video output")


def test_cli_notes_reads_linux_packages_and_several_patch_dirs(tmp_path):
    shared, linux = tmp_path / "patches", tmp_path / "patches-linux"
    for d, name in ((shared, "0001-a.patch"), (linux, "0001-build-linux.patch")):
        d.mkdir()
        (d / name).write_text("")
    pk = tmp_path / "pk.txt"
    pk.write_text("# runtime\ntcsh\nmesa-libGL\n")
    out = tmp_path / "n.md"
    rc = main(["notes", "--version", "v", "--upstream-version", "4.1.0", "--upstream-branch", "b", "--sha", "s",
               "--patch-dir", str(shared), str(linux), "--out", str(out), "--macos-min", "11.0",
               "--linux-packages-file", str(pk)])
    text = out.read_text(encoding="utf-8")
    assert rc == 0 and "dnf install tcsh mesa-libGL" in text
    assert "0001-a.patch" in text and "0001-build-linux.patch" in text


def test_notes_say_what_rvio_and_rvio_sw_need_on_linux():
    # The package leaves OSMesa to the machine (a bundled newer Mesa crashed on 9.0), so render-node
    # admins must learn it from the notes, not the operator README.
    n = render_notes("v4.1.0-1", "4.1.0", "RB-4.1.X-VFX2025", "abc1234", [], macos_min="11.0", linux_packages=["tcsh"])
    linux = n[n.index("**Linux:**"):n.index("## Video output")]
    assert "`rvio`" in linux and "X display" in linux
    assert "`rvio_sw`" in linux and "mesa-compat-libOSMesa" in linux and "mesa-libOSMesa" in linux
