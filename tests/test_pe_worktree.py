"""Tests for lib/pe_worktree.py: the temporary worktree that two skill scripts share, in temporary repositories."""
import shutil
import tempfile
from pathlib import Path

import pytest

from pe_worktree import WorktreeError, temporary_worktree
from support import commit, git, init_repo


def worktree_entries(repo: Path) -> int:
    return len(git(repo, "worktree", "list").splitlines())


@pytest.fixture
def repo(tmp_path, monkeypatch) -> Path:
    """A repository with one commit, as the current folder; its temporary folders go to ``tmp_path / "scratch"``."""
    repo = init_repo(tmp_path / "repo")
    commit(repo, {"a.txt": "one\n"}, "one")
    (tmp_path / "scratch").mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "scratch"))  # tempfile caches its folder: env comes too late
    monkeypatch.chdir(repo)
    return repo


def test_the_temporary_worktree_is_removed_on_success_and_on_failure(repo):
    tip = git(repo, "rev-parse", "HEAD").strip()
    scratch = repo.parent / "scratch"
    with temporary_worktree(tip, "pe-test-") as folder:
        assert (Path(folder) / "a.txt").read_text(encoding="utf-8") == "one\n"
        assert Path(folder).parent.resolve() == scratch.resolve() and Path(folder).name.startswith("pe-test-")
        assert worktree_entries(repo) == 2
    assert worktree_entries(repo) == 1 and not Path(folder).exists()

    with pytest.raises(RuntimeError):
        with temporary_worktree(tip, "pe-test-") as failed:
            raise RuntimeError("the body failed")
    assert worktree_entries(repo) == 1 and not Path(failed).exists() and list(scratch.iterdir()) == []


def test_a_worktree_that_cannot_be_added_raises_the_typed_error(repo):
    with pytest.raises(WorktreeError):
        with temporary_worktree("no-such-revision", "pe-test-"):
            pytest.fail("the body must not run")
    assert worktree_entries(repo) == 1 and list((repo.parent / "scratch").iterdir()) == []  # its first folder is gone


def test_a_folder_the_body_deletes_leaves_no_record(repo):
    """``git worktree remove --force`` drops the record of a worktree whose folder is gone: the only cleanup there is."""
    with temporary_worktree(git(repo, "rev-parse", "HEAD").strip(), "pe-test-") as folder:
        shutil.rmtree(folder)
    assert worktree_entries(repo) == 1


def test_a_worktree_moved_by_hand_still_works_after_a_temporary_worktree(repo):
    """Git marks a worktree moved by hand ``prunable`` while it still works: a ``git worktree prune`` would cut it off,
    so the temporary worktree removes only its own record."""
    tip = git(repo, "rev-parse", "HEAD").strip()
    git(repo, "worktree", "add", "-q", "--detach", str(repo.parent / "added"))
    (repo.parent / "added").rename(repo.parent / "moved")
    with temporary_worktree(tip, "pe-test-"):
        pass
    assert git(repo.parent / "moved", "rev-parse", "HEAD").strip() == tip and worktree_entries(repo) == 2
