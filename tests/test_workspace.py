"""`main.py start`: creates everything, or nothing at all."""

import pytest
from conftest import git, make_repo

import workspace
from workspace import WorkspaceError, create_workspace


@pytest.fixture
def setup(tmp_path, monkeypatch):
    """Two throwaway repositories and a throwaway project folder."""
    backend = make_repo(tmp_path / "back")
    frontend = make_repo(tmp_path / "front")
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setattr(workspace, "ROOT", project)
    monkeypatch.setenv("AI_TEAM_BACKEND_REPO", str(backend))
    monkeypatch.setenv("AI_TEAM_FRONTEND_REPO", str(frontend))
    return backend, frontend, project


def branches(repo):
    return git(repo, "branch", "--list", "ai/*", "--format=%(refname:short)").split()


def test_creates_worktrees_branches_and_task_files(setup):
    backend, frontend, project = setup
    create_workspace("My Task", "Build it")

    task_dir = project / "tasks" / "my-task"
    assert sorted(p.name for p in task_dir.iterdir()) == [
        "backend-prompt.md", "feature.md", "frontend-prompt.md", "manifest.json"]
    assert (project / "workspaces" / "my-task" / "backend" / "README.md").is_file()
    assert branches(backend) == ["ai/my-task-backend"]
    assert branches(frontend) == ["ai/my-task-frontend"]
    assert "Build it" in (task_dir / "feature.md").read_text(encoding="utf-8")


def test_refuses_an_existing_task(setup):
    create_workspace("dup", "x")
    with pytest.raises(WorkspaceError, match="already exists"):
        create_workspace("dup", "x")


def test_refuses_a_dirty_repository(setup):
    backend, _, project = setup
    (backend / "untracked.txt").write_text("x", encoding="utf-8")
    with pytest.raises(WorkspaceError, match="uncommitted"):
        create_workspace("dirty", "x")
    assert not (project / "tasks").exists()


def test_refuses_an_existing_branch_before_creating_anything(setup):
    backend, frontend, project = setup
    git(frontend, "branch", "ai/taken-frontend")
    with pytest.raises(WorkspaceError, match="already exists"):
        create_workspace("taken", "x")
    assert branches(backend) == []
    assert not (project / "workspaces").exists()


def test_rolls_back_everything_when_the_second_repository_fails(setup, tmp_path, monkeypatch):
    backend, _, project = setup
    empty = make_repo(tmp_path / "empty", commit=False)  # no HEAD: `git worktree add` fails
    monkeypatch.setenv("AI_TEAM_FRONTEND_REPO", str(empty))

    with pytest.raises(workspace.GitError):
        create_workspace("half", "x")
    assert branches(backend) == []
    assert "workspaces/half" not in git(backend, "worktree", "list")
    assert not (project / "tasks" / "half").exists()
    assert not (project / "workspaces" / "half").exists()


def test_rolls_back_on_ctrl_c(setup, monkeypatch):
    backend, frontend, project = setup

    def interrupted(*_args, **_kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(workspace, "write_file", interrupted)
    with pytest.raises(KeyboardInterrupt):
        create_workspace("stop", "x")
    assert branches(backend) == branches(frontend) == []
    assert not (project / "tasks" / "stop").exists()
    assert not (project / "workspaces" / "stop").exists()
