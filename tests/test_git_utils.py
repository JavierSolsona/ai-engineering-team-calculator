import pytest
from conftest import git as raw_git

from git_utils import GitError, branch_exists, git, git_ok, git_run


def test_git_returns_stripped_output(repo):
    assert git(["branch", "--show-current"], repo) == "main"


def test_git_raises_with_gits_error_message(repo):
    with pytest.raises(GitError) as error:
        git(["rev-parse", "--verify", "no-such-branch"], repo)
    assert "rev-parse" in str(error.value)
    assert str(repo) in str(error.value)


def test_git_run_without_check_never_raises(repo):
    assert git_run(["rev-parse", "--verify", "nope"], repo, check=False).returncode != 0


def test_git_ok_and_branch_exists(repo):
    raw_git(repo, "branch", "feature")
    assert git_ok(["merge-base", "--is-ancestor", "feature", "main"], repo)
    assert branch_exists("feature", repo)
    assert not branch_exists("missing", repo)
