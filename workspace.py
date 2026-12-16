"""Create a task workspace: Git worktrees and branches, plus the task files.

Used by `main.py start`. For each repository in config/project.toml it creates
the branch ai/<task>-<name> in the original repository and checks it out as a
worktree in workspaces/<task>/<name>. It writes feature.md, the developer
prompts and manifest.json in tasks/<task>/. Nothing is committed.

If anything fails (or you press Ctrl-C) halfway, everything created so far is
removed again: worktrees, the new branches, tasks/<task>/ and workspaces/<task>/.
"""

import json
import shutil
import sys
from pathlib import Path

from git_utils import GitError, branch_exists, git, git_run
from team_config import ROOT, display_path, load_config, slugify


class WorkspaceError(ValueError):
    """The workspace cannot be created (bad input or repository state)."""


def validate_repository(path, name):
    path = Path(path).expanduser().resolve()

    if not path.is_dir():
        raise WorkspaceError(f"{name} repository does not exist: {path}")

    try:
        git(["rev-parse", "--show-toplevel"], path)
    except GitError:
        raise WorkspaceError(f"{name} repository is not a Git repository: {path}") from None

    if git(["status", "--porcelain"], path):
        raise WorkspaceError(
            f"{name} repository has uncommitted or untracked changes. "
            "Please clean it before creating an AI workspace."
        )

    return path


def create_worktree(repo, destination, branch):
    destination.parent.mkdir(parents=True, exist_ok=True)

    if destination.exists():
        raise WorkspaceError(f"Workspace already exists: {destination}")

    git_run(["worktree", "add", "-b", branch, str(destination), "HEAD"], repo)
    print(f"Created worktree {destination} on new branch {branch}")


def rollback(created, task_dir, workspace_dir):
    """Undo a half-created workspace. Reports what it could not undo; never raises."""
    problems = []
    for repo, destination, branch in reversed(created):
        for args in (["worktree", "remove", "--force", str(destination)], ["branch", "-D", branch]):
            result = git_run(args, repo, check=False)
            if result.returncode != 0:
                problems.append(f"`git {' '.join(args)}` in {repo}: {result.stderr.strip()}")
    for folder in (task_dir, workspace_dir):
        if folder.exists():
            shutil.rmtree(folder, ignore_errors=True)
        if folder.exists():
            problems.append(f"could not delete {folder}")
    if problems:
        print("\nRollback incomplete; remove these by hand:", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
    else:
        print("\nRolled back: nothing from this task was left behind.", file=sys.stderr)


def write_file(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content.strip() + "\n", encoding="utf-8")


def create_workspace(task, description):
    config = load_config()
    slug = slugify(task)

    repositories = {
        name: validate_repository(
            details["path"],
            name,
        )
        for name, details in config["repositories"].items()
    }

    task_dir = ROOT / "tasks" / slug
    workspace_dir = ROOT / "workspaces" / slug

    if task_dir.exists() or workspace_dir.exists():
        raise WorkspaceError(f"Task '{slug}' already exists. Choose another task name.")

    # Checked before creating anything: rollback deletes these branches, so they must be new.
    for name, repo in repositories.items():
        if branch_exists(f"ai/{slug}-{name}", repo):
            raise WorkspaceError(
                f"Branch ai/{slug}-{name} already exists in {repo} (left from an earlier task?). "
                "Delete it or choose another task name."
            )

    created = []  # (original repository, worktree folder, branch), for rollback

    try:
        for name, repo in repositories.items():
            destination = workspace_dir / name
            branch = f"ai/{slug}-{name}"

            create_worktree(
                repo,
                destination,
                branch,
            )

            created.append((repo, destination, branch))

        write_file(
            task_dir / "feature.md",
            display_path(f"""
# Feature: {task}

{description}

## Repositories

- Backend: {repositories.get("backend")}
- Frontend: {repositories.get("frontend")}

## Rules

- Do not commit changes.
- Do not push changes.
- Do not modify the original repositories.
- Work only inside the assigned worktree.
- Follow the existing project architecture.
"""),
        )

        backend_prompt = f"""
You are the backend developer for this feature.

Read the feature requirements here:
{task_dir / "feature.md"}

Your working directory is this backend Git worktree:
{workspace_dir / "backend"}

Instructions:

1. Inspect the existing Django project and understand its architecture.
2. Explain your implementation plan before changing files.
3. Define the API contract needed by the frontend.
4. Save the contract here:
   {task_dir / "api-contract.md"}
5. Implement the backend changes.
6. Add or update relevant tests.
7. Run the relevant tests and report the results.
8. Do not commit or push anything.
9. Do not modify files outside your assigned worktree,
   except the API contract file specified above.

Do not assume the frontend API structure. Document the actual
endpoint, HTTP method, parameters, response fields, and errors.
"""

        frontend_prompt = f"""
You are the frontend developer for this feature.

Read the feature requirements here:
{task_dir / "feature.md"}

Read the backend API contract here, if it exists:
{task_dir / "api-contract.md"}

Your working directory is this frontend Git worktree:
{workspace_dir / "frontend"}

Instructions:

1. Inspect the existing React application architecture.
2. Explain your implementation plan before changing files.
3. Follow existing components, styling, and state-management patterns.
4. Implement the requested interface.
5. Integrate with the documented backend API.
6. Add or update relevant tests.
7. Run the relevant tests and report the results.
8. Do not commit or push anything.
9. Do not modify files outside your assigned worktree.
10. If the API contract is missing or unclear, stop and report
    what needs clarification instead of inventing an endpoint.
"""

        write_file(
            task_dir / "backend-prompt.md",
            backend_prompt,
        )

        write_file(
            task_dir / "frontend-prompt.md",
            frontend_prompt,
        )

        manifest = {
            "task": task,
            "slug": slug,
            "repositories": {
                name: {
                    "original": str(repo),
                    "worktree": str(workspace_dir / name),
                    "branch": f"ai/{slug}-{name}",
                    # where the branch started: the Code Reviewer reviews base → now
                    "base_commit": git(["rev-parse", "HEAD"], workspace_dir / name),
                }
                for name, repo in repositories.items()
            },
        }

        write_file(
            task_dir / "manifest.json",
            json.dumps(manifest, indent=2),
        )

    except BaseException:  # also Ctrl-C: never leave a half-created task behind
        rollback(created, task_dir, workspace_dir)
        raise

    print("\nWorkspace created successfully.")
    print(f"Task files: {task_dir}")
    print(f"Worktrees: {workspace_dir}")

    for name in repositories:
        print(f"  {name}: {workspace_dir / name}")

    print("\nNext: run the whole team with")
    print(f"  uv run python orchestrator.py --task {slug}")
