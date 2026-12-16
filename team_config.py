"""Shared configuration and task-path helpers for the orchestration tools."""

from __future__ import annotations

import json
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config" / "project.toml"
TASKS_DIR = ROOT / "tasks"
WORKSPACES_DIR = ROOT / "workspaces"

REPOSITORIES = ("backend", "frontend")


def slugify(value: str) -> str:
    """Task name -> folder/branch name: "Calculator History" -> calculator-history."""
    slug = re.sub(
        r"[^a-z0-9-]+",
        "-",
        value.lower(),
    ).strip("-")

    if not slug:
        raise ValueError("Task name must contain letters or numbers.")

    return slug


def repository_env_var(name: str) -> str:
    """Environment variable that overrides a repository's path, e.g. AI_TEAM_BACKEND_REPO."""
    return f"AI_TEAM_{name.upper()}_REPO"


def load_config() -> dict:
    with CONFIG_PATH.open("rb") as file:
        config = tomllib.load(file)
    # Repository paths: AI_TEAM_<NAME>_REPO wins over config; `~` and $VARS are
    # expanded, and a relative path is relative to this project's folder.
    for name, details in config.get("repositories", {}).items():
        raw = os.environ.get(repository_env_var(name)) or details.get("path")
        if not raw:
            raise ValueError(f"No path for the {name} repository: set "
                             f"{repository_env_var(name)} or [repositories.{name}] path.")
        path = Path(os.path.expandvars(raw)).expanduser()
        details["path"] = str(path if path.is_absolute() else (ROOT / path).resolve())
    return config


# Task documents kept in Git (see .gitignore); everything else in a task folder is local.
SHARED_DOCUMENTS = ("feature.md", "implementation-plan.md", "api-contract.md", "final-review.md")

# Rule given to every agent that writes one of SHARED_DOCUMENTS.
SHARED_DOCUMENT_RULE = (
    "This document is kept in Git and shared: never write absolute paths in it. Name files "
    "by their path inside the repository (for example `backend: calculator/views.py`), and "
    "task files relative to this project (for example `tasks/<task>/api-contract.md`)."
)


def display_path(text: str) -> str:
    """Text with this machine's absolute folders made relative, for documents kept in Git.

    <project>/x -> x, <project's parent>/x -> ../x, <home>/x -> ~/x.
    """
    return (text.replace(f"{ROOT}/", "")
                .replace(f"{ROOT.parent}/", "../")
                .replace(f"{Path.home()}/", "~/"))


def relativize_documents(task_dir: Path) -> list[str]:
    """Rewrite absolute paths in a task's shared documents; return the names changed."""
    changed = []
    for name in SHARED_DOCUMENTS:
        path = task_dir / name
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        fixed = display_path(text)
        if fixed != text:
            path.write_text(fixed, encoding="utf-8")
            changed.append(name)
    return changed


@dataclass(frozen=True)
class TaskPaths:
    slug: str
    task_dir: Path
    workspace_dir: Path
    manifest: dict = field(repr=False)

    def worktree(self, repository: str) -> Path:
        return Path(self.manifest["repositories"][repository]["worktree"])

    def original(self, repository: str) -> Path:
        return Path(self.manifest["repositories"][repository]["original"])

    def run_dir(self, run_number: int) -> Path:
        return self.task_dir / "runs" / f"run-{run_number}"


def task_paths(task: str) -> TaskPaths:
    task_dir = TASKS_DIR / task
    workspace_dir = WORKSPACES_DIR / task
    manifest_path = task_dir / "manifest.json"

    if not manifest_path.is_file():
        raise FileNotFoundError(
            f"Task manifest does not exist: {manifest_path}. "
            "Create the workspace using main.py first."
        )

    if not workspace_dir.is_dir():
        raise FileNotFoundError(f"Workspace does not exist: {workspace_dir}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    for repository in REPOSITORIES:
        worktree = Path(manifest["repositories"][repository]["worktree"])
        if not worktree.is_dir():
            raise FileNotFoundError(f"{repository} worktree is missing: {worktree}")

    return TaskPaths(task, task_dir, workspace_dir, manifest)


def is_within(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False
