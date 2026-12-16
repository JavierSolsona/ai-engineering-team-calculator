"""Small Git helpers shared by every tool, plus the Git snapshot used as a guard.

    git_run(["status", "--porcelain"], cwd)   -> CompletedProcess (never raises with check=False)
    git(["rev-parse", "HEAD"], cwd)           -> stdout, stripped; raises GitError on failure
    git_ok(["merge-base", ...], cwd)          -> True if the command exits 0

Output is always captured, so Git's own messages don't interleave with ours;
on failure GitError carries the command, the folder and Git's error text.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from team_config import REPOSITORIES, task_paths


class GitError(RuntimeError):
    """A git command failed."""


def git_run(args: list[str], cwd: Path, *, check: bool = True) -> subprocess.CompletedProcess:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)
    if check and result.returncode != 0:
        raise GitError(f"`git {' '.join(args)}` failed in {cwd}:\n{result.stderr.strip()}")
    return result


def git(args: list[str], cwd: Path, *, check: bool = True) -> str:
    return git_run(args, cwd, check=check).stdout.strip()


def git_ok(args: list[str], cwd: Path) -> bool:
    return git_run(args, cwd, check=False).returncode == 0


def untracked_files(worktree: Path) -> list[str]:
    """New files Git doesn't ignore. NUL-separated (-z), so names with non-ASCII or
    special characters come back as real paths instead of Git's quoted form."""
    output = git_run(["ls-files", "-z", "--others", "--exclude-standard"], worktree).stdout
    return [name for name in output.split("\0") if name]


def tracked_changes(worktree: Path) -> list[str]:
    """`git diff HEAD --name-status` lines ("M<TAB>path", "R100<TAB>old<TAB>new"), with real paths."""
    fields = git_run(["diff", "HEAD", "--name-status", "-z"], worktree).stdout.split("\0")
    lines, i = [], 0
    while i < len(fields) and fields[i]:
        status = fields[i]
        count = 2 if status[0] in "RC" else 1  # renames and copies list the old and the new path
        lines.append("\t".join([status, *fields[i + 1:i + 1 + count]]))
        i += 1 + count
    return lines


def branch_exists(branch: str, repository: Path) -> bool:
    return git_ok(["rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"], repository)


def git_snapshot(task: str) -> dict:
    """What agents must not change: worktree branch/HEAD, original repos' state."""
    paths = task_paths(task)
    snapshot = {}
    for repository in REPOSITORIES:
        worktree = paths.worktree(repository)
        original = paths.original(repository)
        snapshot[repository] = {
            "worktree_branch": git(["branch", "--show-current"], worktree),
            "worktree_head": git(["rev-parse", "HEAD"], worktree),
            "original_head": git(["rev-parse", "HEAD"], original),
            "original_status": git(["status", "--porcelain"], original),
        }
    return snapshot
