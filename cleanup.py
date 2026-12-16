"""Clean up finished tasks: worktrees, task branches and, optionally, their records.

    uv run python main.py clean --list
    uv run python main.py clean --task <task> [--dry-run] [--records] [--keep-branches] [--force] [--yes]

For each repository (backend, frontend) of the task:
1. Worktree: removed with `git worktree remove`. If its folder was already
   deleted by hand, Git's record of it is pruned. A worktree with uncommitted
   or untracked changes is never removed without --force.
2. Branch ai/<task>-<repository>: deleted only when its work is merged, that is
   - its pull request on GitHub is merged at the branch's last commit (this
     covers squash and rebase merges; read-only `gh` call), or
   - the branch is already contained in the original repository's HEAD or in
     origin's default branch.
   Unmerged branches are kept and reported. With --force they are deleted too.
3. The empty workspaces/<task>/ folder is removed.

--records also deletes the task's logs, test runs, publish drafts, review
rounds, review state and saved progress (state/<task>.sqlite). The documents
tracked in Git are always kept: feature.md, implementation-plan.md,
api-contract.md and final-review.md.

It never pushes, never deletes branches on GitHub, and never touches Docker
containers, images or volumes. It shows the plan and asks before doing
anything. Anything that would lose work (uncommitted changes, commits that
exist nowhere else, an unfinished run) is refused unless you pass --force,
and then you must type the task name to confirm.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from git_utils import GitError, git, git_ok, git_run
from team_config import REPOSITORIES, ROOT, SHARED_DOCUMENTS, TASKS_DIR, WORKSPACES_DIR

STATE_DIR = ROOT / "state"
KEPT_DOCUMENTS = SHARED_DOCUMENTS  # the task documents kept in Git


class CleanupError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# Git helpers
# ---------------------------------------------------------------------------


def _worktrees(original: Path) -> dict[Path, str | None]:
    """Worktrees registered in a repository: path -> checked-out branch (None if detached)."""
    registered: dict[Path, str | None] = {}
    current = None
    for line in git(["worktree", "list", "--porcelain"], original).splitlines():
        if line.startswith("worktree "):
            current = Path(line.removeprefix("worktree ")).resolve()
            registered[current] = None
        elif line.startswith("branch ") and current is not None:
            registered[current] = line.removeprefix("branch ").removeprefix("refs/heads/")
    return registered


def _contained_in_main_line(original: Path, tip: str) -> str | None:
    for ref, label in (("HEAD", "the original repository's HEAD"),
                       ("refs/remotes/origin/HEAD", "origin's default branch")):
        if (git_ok(["rev-parse", "--verify", "--quiet", ref], original)
                and git_ok(["merge-base", "--is-ancestor", tip, ref], original)):
            return f"already in {label}"
    return None


def _merged_pull_request(original: Path, branch: str, tip: str) -> tuple[str | None, str | None]:
    """(why the branch counts as merged, or None; a note when GitHub says something else)."""
    if shutil.which("gh") is None:
        return None, "GitHub not checked: gh is not on PATH"
    from pr_review import ReviewError, github_repo

    try:
        owner, name = github_repo(original)
    except ReviewError as error:
        return None, "GitHub not checked: " + " ".join(str(error).split())
    result = subprocess.run(
        ["gh", "pr", "list", "--repo", f"{owner}/{name}", "--head", branch, "--state", "merged",
         "--json", "number,headRefOid"],
        capture_output=True, text=True, check=False,
    )
    if result.returncode != 0:
        return None, "GitHub not checked: " + " ".join(result.stderr.split())[:200]
    prs = json.loads(result.stdout or "[]")
    for pr in prs:
        if pr["headRefOid"] == tip:
            return f"PR #{pr['number']} merged", None
    if prs:
        return None, f"PR #{prs[0]['number']} was merged, but the branch has commits made after it"
    return None, None


# ---------------------------------------------------------------------------
# What a task looks like now
# ---------------------------------------------------------------------------


@dataclass
class RepositoryState:
    repository: str
    original: Path
    worktree: Path
    branch: str
    registered: bool = False           # Git still lists the worktree
    exists: bool = False               # the folder exists
    changes: list[str] = field(default_factory=list)  # `git status --porcelain` of the worktree
    tip: str | None = None             # last commit of the branch (None: branch deleted)
    checked_out_elsewhere: Path | None = None
    merged: str | None = None          # why the branch counts as merged
    pushed: bool = False               # origin/<branch> contains the tip
    note: str | None = None


def load_manifest(task: str) -> dict:
    path = TASKS_DIR / task / "manifest.json"
    if not path.is_file():
        raise CleanupError(f"Unknown task: {task} (no {path})")
    return json.loads(path.read_text(encoding="utf-8"))


def inspect(repository: str, entry: dict) -> RepositoryState:
    original = Path(entry["original"])
    state = RepositoryState(repository, original, Path(entry["worktree"]).resolve(), entry["branch"])
    if not original.is_dir():
        state.note = f"original repository {original} not found: nothing to check"
        return state

    worktrees = _worktrees(original)
    state.registered = state.worktree in worktrees
    state.exists = state.worktree.is_dir()
    if state.registered and state.exists:
        state.changes = git(["status", "--porcelain"], state.worktree).splitlines()

    tip = git_run(["rev-parse", "--verify", "--quiet", f"refs/heads/{state.branch}"], original, check=False)
    if tip.returncode != 0:
        return state
    state.tip = tip.stdout.strip()

    for path, branch in worktrees.items():
        if branch == state.branch and path != state.worktree:
            state.checked_out_elsewhere = path

    remote_ref = f"refs/remotes/origin/{state.branch}"
    state.pushed = (git_ok(["rev-parse", "--verify", "--quiet", remote_ref], original)
                    and git_ok(["merge-base", "--is-ancestor", state.tip, remote_ref], original))
    state.merged = _contained_in_main_line(original, state.tip)
    if state.merged is None:
        state.merged, state.note = _merged_pull_request(original, state.branch, state.tip)
    return state


def unfinished_run(task: str) -> str | None:
    if not (STATE_DIR / f"{task}.sqlite").exists():
        return None
    from publisher import unfinished_runs

    found = unfinished_runs(task)
    return found[-1] if found else None


def record_paths(task: str) -> list[Path]:
    """Everything --records deletes (the kept documents excluded)."""
    task_dir = TASKS_DIR / task
    paths = [p for p in sorted(task_dir.iterdir()) if p.name not in KEPT_DOCUMENTS] if task_dir.is_dir() else []
    paths += [p for p in (STATE_DIR / f"{task}.sqlite{s}" for s in ("", "-wal", "-shm")) if p.exists()]
    return paths


def disk_usage(path: Path) -> str:
    if not path.exists():
        return "-"
    result = subprocess.run(["du", "-sh", str(path)], capture_output=True, text=True, check=False)
    return result.stdout.split()[0] if result.returncode == 0 and result.stdout else "?"


# ---------------------------------------------------------------------------
# The plan
# ---------------------------------------------------------------------------


@dataclass
class Step:
    description: str
    action: Callable[[], object]  # returns a message (str) when it decided to skip


@dataclass
class Plan:
    steps: list[Step] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)       # left alone, with the reason
    blockers: list[str] = field(default_factory=list)   # refused without --force
    losses: list[str] = field(default_factory=list)     # what --force throws away


def _remove_tree(path: Path) -> Callable[[], None]:
    def action() -> None:
        try:
            shutil.rmtree(path) if path.is_dir() else path.unlink()
        except PermissionError as error:
            raise CleanupError(
                f"No permission to delete {error.filename} (probably created by a Docker "
                "container as root). Delete it with sudo, then run clean again."
            ) from error
    return action


def plan_repository(state: RepositoryState, plan: Plan, *, force: bool, keep_branches: bool) -> None:
    name, original, worktree = state.repository, state.original, state.worktree

    # 1. The worktree.
    if state.registered and state.exists:
        if state.changes and not force:
            plan.blockers.append(
                f"{name}: {worktree} has uncommitted changes in {len(state.changes)} file(s). "
                "Publish or discard them first, or use --force to throw them away."
            )
        else:
            if state.changes:
                plan.losses.append(f"{name}: uncommitted changes in {len(state.changes)} file(s)")
            flags = ["--force"] if state.changes else []
            plan.steps.append(Step(
                f"{name}: remove worktree {worktree} (including git-ignored files: "
                "installed dependencies, local database, .env)",
                lambda: _remove_worktree(original, worktree, flags),
            ))
    elif state.registered:
        plan.steps.append(Step(
            f"{name}: forget the deleted worktree {worktree} (git worktree prune)",
            lambda: git_run(["worktree", "prune"], original),
        ))
    elif state.exists:
        if any(worktree.iterdir()):
            plan.blockers.append(
                f"{name}: {worktree} exists but is not a worktree of {original}. "
                "Check what it is and delete it by hand."
            )
        else:
            plan.steps.append(Step(f"{name}: remove the empty folder {worktree}", worktree.rmdir))

    # 2. The branch.
    branch = state.branch
    if state.tip is None:
        if original.is_dir():
            plan.kept.append(f"{name}: branch {branch} is already deleted")
    elif keep_branches:
        plan.kept.append(f"{name}: branch {branch} kept (--keep-branches)")
    elif state.checked_out_elsewhere:
        plan.kept.append(f"{name}: branch {branch} kept: it is checked out in {state.checked_out_elsewhere}")
    elif state.merged:
        plan.steps.append(Step(
            f"{name}: delete local branch {branch} ({state.merged})",
            lambda: _delete_branch(original, branch),
        ))
    else:
        where = "it is on origin" if state.pushed else "its commits exist only in this branch"
        reason = f"not merged ({state.note or 'no merged pull request found'}); {where}"
        if force:
            if not state.pushed:
                plan.losses.append(f"{name}: the commits of branch {branch} ({reason})")
            plan.steps.append(Step(
                f"{name}: delete local branch {branch} anyway (--force; {reason})",
                lambda: _delete_branch(original, branch),
            ))
        else:
            plan.kept.append(f"{name}: branch {branch} kept: {reason}. --force deletes it.")


def _delete_branch(original: Path, branch: str) -> None:
    # -D, not -d: squash-merged branches look unmerged to Git; the plan
    # only gets here when the branch is merged (or with --force).
    git_run(["branch", "-D", branch], original)


def _remove_worktree(original: Path, worktree: Path, flags: list[str]) -> None:
    result = git_run(["worktree", "remove", *flags, str(worktree)], original, check=False)
    if result.returncode == 0:
        return
    if "Permission denied" in result.stderr:
        raise CleanupError(
            f"Could not remove {worktree}: some files belong to another user (probably "
            f"created by a Docker container as root). Delete the folder with sudo, then "
            f"run clean again (it will prune Git's record).\n{result.stderr.strip()}"
        )
    raise CleanupError(f"`git worktree remove` failed for {worktree}:\n{result.stderr.strip()}")


def build_plan(task: str, *, force: bool, keep_branches: bool, records: bool) -> Plan:
    manifest = load_manifest(task)
    plan = Plan()

    running = unfinished_run(task)
    if running:
        message = f"An unfinished {running} exists: after cleaning it can't be resumed."
        if force:
            plan.losses.append(message)
        else:
            plan.blockers.append(message + " Finish it (orchestrator.py --resume), discard it "
                                 "(--fresh), or use --force.")

    for repository in REPOSITORIES:
        entry = manifest["repositories"].get(repository)
        if entry:
            plan_repository(inspect(repository, entry), plan, force=force, keep_branches=keep_branches)

    workspace = WORKSPACES_DIR / task
    if workspace.is_dir():
        def remove_workspace() -> str | None:
            if workspace.is_dir() and any(workspace.iterdir()):
                return "it is not empty"
            if workspace.is_dir():
                workspace.rmdir()
        plan.steps.append(Step(f"remove {workspace} once it is empty", remove_workspace))

    if records:
        manifest_path = TASKS_DIR / task / "manifest.json"
        for path in record_paths(task):
            if path != manifest_path:
                plan.steps.append(Step(f"delete record {path.relative_to(ROOT)}", _remove_tree(path)))

        def remove_manifest() -> str | None:
            # Last, and only when nothing is left: clean needs it to find what remains.
            left = [s for s in (inspect(r, e) for r, e in manifest["repositories"].items())
                    if s.registered or s.exists or s.tip]
            if left:
                return f"{', '.join(s.repository for s in left)} still has a worktree or branch"
            manifest_path.unlink(missing_ok=True)
        plan.steps.append(Step(
            f"delete record {manifest_path.relative_to(ROOT)} (last, once no worktree or branch is left)",
            remove_manifest,
        ))
        kept = [d for d in KEPT_DOCUMENTS if (TASKS_DIR / task / d).is_file()]
        if kept:
            plan.kept.append(f"documents kept in tasks/{task}/: {', '.join(kept)}")
    else:
        plan.kept.append(f"records kept: tasks/{task}/ and state/{task}.sqlite (--records deletes "
                         "everything there except the documents)")

    plan.kept.append("never touched: branches on GitHub, Docker containers, images and volumes")
    return plan


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def clean(task: str, *, dry_run: bool = False, force: bool = False, keep_branches: bool = False,
          records: bool = False, yes: bool = False) -> None:
    print(f"Checking task {task!r} (worktrees, branches, GitHub pull requests)…")
    plan = build_plan(task, force=force, keep_branches=keep_branches, records=records)

    print("\nWill do:" if plan.steps else "\nNothing to remove.")
    for step in plan.steps:
        print(f"  - {step.description}")
    if plan.kept:
        print("\nLeft alone:")
        for item in plan.kept:
            print(f"  - {item}")

    if plan.blockers:
        print("\nREFUSED, nothing was changed:")
        for item in plan.blockers:
            print(f"  - {item}")
        raise CleanupError("Cleanup refused (see above).")

    if plan.losses:
        print("\nWARNING: --force throws away work that exists nowhere else:")
        for item in plan.losses:
            print(f"  - {item}")

    if not plan.steps:
        return
    if dry_run:
        print("\nDry run: nothing was changed.")
        return

    if plan.losses:
        if input(f"\nType the task name ({task}) to confirm: ").strip() != task:
            print("Cancelled. Nothing was changed.")
            return
    elif not yes and input("\nDo it? [y/N]: ").strip().lower() not in {"y", "yes"}:
        print("Cancelled. Nothing was changed.")
        return

    failures = 0
    for step in plan.steps:
        try:
            skipped = step.action()
            if isinstance(skipped, str):
                print(f"  skipped: {step.description}: {skipped}")
            else:
                print(f"  done: {step.description}")
        except (CleanupError, GitError) as error:
            failures += 1
            print(f"  FAILED: {step.description}\n    {error}")
    if failures:
        raise CleanupError(f"{failures} step(s) failed (see above). Fix the cause and run clean again.")
    print(f"\nTask {task!r} cleaned up.")


def _describe(state: RepositoryState) -> str:
    if state.registered and state.exists:
        tree = f"worktree ({len(state.changes)} changed)" if state.changes else "worktree"
    elif state.registered:
        tree = "worktree deleted, not pruned"
    elif state.exists:
        tree = "stray folder"
    else:
        tree = "no worktree"
    if state.tip is None:
        branch = "no branch"
    elif state.merged:
        branch = state.merged
    else:
        branch = "pushed, not merged" if state.pushed else "local only, not merged"
    return f"{tree}; {branch}"


def list_tasks() -> None:
    tasks = sorted(p.name for p in TASKS_DIR.iterdir() if (p / "manifest.json").is_file()) \
        if TASKS_DIR.is_dir() else []
    if not tasks:
        print("No tasks.")
        return
    print("Checking tasks (worktrees, branches, GitHub pull requests)…\n")
    rows = []
    for task in tasks:
        manifest = load_manifest(task)
        states = {r: inspect(r, e) for r, e in manifest["repositories"].items()}
        rows.append((
            task,
            *(_describe(states[r]) if r in states else "-" for r in REPOSITORIES),
            disk_usage(WORKSPACES_DIR / task),
            unfinished_run(task) or "-",
        ))
    header = ("Task", *REPOSITORIES, "Workspace", "Unfinished run")
    widths = [max(len(str(row[i])) for row in [header, *rows]) for i in range(len(header))]
    for row in [header, tuple("-" * w for w in widths), *rows]:
        print("  ".join(str(cell).ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip())
    print("\nClean one with: uv run python main.py clean --task <task> --dry-run   (then without --dry-run)")
