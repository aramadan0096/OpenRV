import subprocess
from pathlib import Path

import pytest

from apply_patches import PatchError, apply_patches, list_patches, main


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-q")
    git(r, "config", "user.email", "t@example.com")
    git(r, "config", "user.name", "t")
    git(r, "config", "core.autocrlf", "false")
    (r / "a.txt").write_bytes(b"hello\n")
    git(r, "add", "a.txt")
    git(r, "commit", "-qm", "init")
    return r


def make_patch(repo: Path, new: bytes, dest: Path) -> None:
    """Write a patch turning a.txt's current content into `new`, then restore a.txt."""
    old = (repo / "a.txt").read_bytes()
    (repo / "a.txt").write_bytes(new)
    dest.write_bytes(git(repo, "diff").encode())
    (repo / "a.txt").write_bytes(old)


def commit_content(repo: Path, content: bytes) -> None:
    (repo / "a.txt").write_bytes(content)
    git(repo, "commit", "-qam", "tmp")


def test_empty_dir_is_noop(repo, tmp_path):
    d = tmp_path / "p"
    d.mkdir()
    (d / ".gitkeep").touch()
    assert apply_patches(d, repo) == []


def test_applies_in_name_order(repo, tmp_path):
    d = tmp_path / "p"
    d.mkdir()
    make_patch(repo, b"hi\n", d / "0001-a.patch")
    # 0002 is made against the post-0001 content, so it only applies after 0001.
    head = git(repo, "rev-parse", "HEAD").strip()
    commit_content(repo, b"hi\n")
    make_patch(repo, b"hey\n", d / "0002-b.patch")
    git(repo, "reset", "-q", "--hard", head)
    assert apply_patches(d, repo) == ["0001-a.patch", "0002-b.patch"]
    assert (repo / "a.txt").read_bytes() == b"hey\n"


def test_failing_patch_names_file(repo, tmp_path):
    d = tmp_path / "p"
    d.mkdir()
    make_patch(repo, b"hi\n", d / "0001-a.patch")
    head = git(repo, "rev-parse", "HEAD").strip()
    commit_content(repo, b"something else\n")
    make_patch(repo, b"other\n", d / "0002-bad.patch")
    git(repo, "reset", "-q", "--hard", head)
    with pytest.raises(PatchError) as e:
        apply_patches(d, repo)
    assert e.value.name == "0002-bad.patch"
    assert (repo / "a.txt").read_bytes() == b"hello\n"  # nothing half-applied
    assert git(repo, "status", "--porcelain") == ""


def test_list_patches_sorted_and_filtered(tmp_path):
    for n in ("0002-b.patch", "0001-a.patch", "README.md", ".gitkeep"):
        (tmp_path / n).touch()
    assert [p.name for p in list_patches(tmp_path)] == ["0001-a.patch", "0002-b.patch"]


def test_cli_failure_exit_1(repo, tmp_path, capsys):
    d = tmp_path / "p"
    d.mkdir()
    (d / "0001-bad.patch").write_text("--- a/a.txt\n+++ b/a.txt\n@@ -1 +1 @@\n-nope\n+x\n")
    assert main([str(d), "--repo-root", str(repo)]) == 1
    assert "::error::Patch 0001-bad.patch does not apply" in capsys.readouterr().out


def test_cli_empty_message(repo, tmp_path, capsys):
    d = tmp_path / "p"
    d.mkdir()
    assert main([str(d), "--repo-root", str(repo)]) == 0
    assert "No build-time patches." in capsys.readouterr().out


def test_lf_patch_applies_to_autocrlf_checkout(tmp_path):
    """Windows runners check out with core.autocrlf=true; LF patches must still apply."""
    src = tmp_path / "src"
    src.mkdir()
    git(src, "init", "-q")
    git(src, "config", "user.email", "t@example.com")
    git(src, "config", "user.name", "t")
    git(src, "config", "core.autocrlf", "false")
    (src / "a.txt").write_bytes(b"hello\nworld\n")
    git(src, "add", "a.txt")
    git(src, "commit", "-qm", "init")
    d = tmp_path / "p"
    d.mkdir()
    make_patch(src, b"hello\nthere\n", d / "0001-a.patch")
    win = tmp_path / "win"
    subprocess.run(["git", "-c", "core.autocrlf=true", "clone", "-q", str(src), str(win)], check=True)
    git(win, "config", "core.autocrlf", "true")
    git(win, "rm", "-q", "--cached", "-r", ".")
    git(win, "reset", "-q", "--hard")
    assert b"\r\n" in (win / "a.txt").read_bytes()
    assert apply_patches(d, win) == ["0001-a.patch"]
    assert (win / "a.txt").read_bytes().replace(b"\r\n", b"\n") == b"hello\nthere\n"


def test_missing_patch_dir_fails(repo, tmp_path):
    with pytest.raises(FileNotFoundError):
        apply_patches(tmp_path / "typo", repo)


def test_cli_missing_patch_dir_exit_1(repo, tmp_path, capsys):
    assert main([str(tmp_path / "typo"), "--repo-root", str(repo)]) == 1
    assert "::error::" in capsys.readouterr().out


def test_rollback_removes_files_added_by_earlier_patches(repo, tmp_path):
    d = tmp_path / "p"
    d.mkdir()
    (repo / "new.txt").write_bytes(b"added\n")
    git(repo, "add", "-N", "new.txt")
    (d / "0001-add.patch").write_bytes(git(repo, "diff").encode())
    git(repo, "reset", "-q")
    (repo / "new.txt").unlink()
    (d / "0002-bad.patch").write_text("--- a/a.txt\n+++ b/a.txt\n@@ -1 +1 @@\n-nope\n+x\n")
    (repo / "keep.txt").write_bytes(b"untracked user file\n")
    with pytest.raises(PatchError):
        apply_patches(d, repo)
    assert not (repo / "new.txt").exists()
    assert (repo / "keep.txt").exists()  # unrelated untracked files survive
