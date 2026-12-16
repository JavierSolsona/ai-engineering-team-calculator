"""Code reviewer: the diff it reviews, its report format, and validation.

The Code Reviewer runs after the automated tests and before QA, in the same
pass. It reads the code (no servers); QA exercises the running app. Their
blocking problems are combined into one rework list by the QA decision.
"""

from __future__ import annotations

import json
from pathlib import Path

from git_utils import git, git_run
from qa_report import BLOCKING, REPOSITORIES, SEVERITIES
from team_config import load_config

MAX_UNTRACKED_BYTES = 200_000

def blocking_severities(config: dict | None = None) -> set[str]:
    """Severities that send code back for rework ([agents.roles.code_reviewer])."""
    config = config or load_config()
    role = config.get("agents", {}).get("roles", {}).get("code_reviewer", {})
    configured = role.get("blocking_severities")
    if configured is None:
        return set(BLOCKING)
    unknown = set(configured) - SEVERITIES
    if unknown:
        raise ValueError(f"[agents.roles.code_reviewer].blocking_severities: unknown {sorted(unknown)}")
    return set(configured)


def schema_description(blocking: set[str]) -> str:
    minor_rule = (
        "  This project fixes minor findings too: each one goes back to the developers.\n"
        "  So report a minor finding only if it is worth a change in this PR (a real\n"
        "  improvement a reviewer would ask for), never a matter of taste."
        if "minor" in blocking else
        "  Listed for the human, no rework."
    )
    return f"""
{{
  "summary": "<one paragraph: overall quality, main risks>",
  "findings": [
    {{
      "id": "CR-1",
      "repository": "backend" | "frontend",
      "severity": "critical" | "major" | "minor",
      "file": "<path relative to the worktree>",
      "line": <line number, or null>,
      "title": "<short title>",
      "evidence": "<what goes wrong and in which concrete case (input, state, call)>",
      "recommended_fix": "<what the developer should change>"
    }}
  ]
}}

Severity (these send the code back for rework: {", ".join(s for s in ("critical", "major", "minor") if s in blocking)}):
- "critical": security hole, data loss, crash, or the feature clearly broken.
- "major": a real bug in a reachable case, a violation of the API contract or
  the approved plan, or new behavior with no test at all.
- "minor": a smaller problem worth fixing: an edge case in a rare configuration,
  missing input validation or documentation that will mislead someone, a test
  that depends on the environment or could be stronger, duplicated logic.
{minor_rule}

Rules:
- Every finding names exactly one repository: the one that must change.
- Only report what you can point at in the code (file and, if possible, line).
- Do NOT report style or formatting: linters and type checks already run.
- Do NOT repeat failed automated checks: they are already blocking.
- Use an empty "findings" list when there are none.
""".strip()


def validate(report: object) -> list[str]:
    if not isinstance(report, dict):
        return ["Top level must be a JSON object."]
    errors: list[str] = []
    if not isinstance(report.get("summary"), str) or not report["summary"].strip():
        errors.append('"summary" must be a non-empty string.')
    findings = report.get("findings")
    if not isinstance(findings, list):
        return errors + ['"findings" must be a list.']
    seen: set[str] = set()
    for index, finding in enumerate(findings):
        where = f"findings[{index}]"
        if not isinstance(finding, dict):
            errors.append(f"{where} must be an object.")
            continue
        for key in ("id", "file", "title", "evidence", "recommended_fix"):
            if not isinstance(finding.get(key), str) or not finding[key].strip():
                errors.append(f"{where}.{key} must be a non-empty string.")
        if finding.get("id") in seen:
            errors.append(f"{where}.id {finding.get('id')!r} is used twice.")
        seen.add(finding.get("id"))
        if finding.get("repository") not in REPOSITORIES:
            errors.append(f'{where}.repository must be "backend" or "frontend".')
        if finding.get("severity") not in SEVERITIES:
            errors.append(f"{where}.severity must be one of {sorted(SEVERITIES)}.")
        line = finding.get("line")
        if line is not None and (not isinstance(line, int) or isinstance(line, bool) or line < 1):
            errors.append(f"{where}.line must be a positive integer or null.")
    return errors


def load(path: Path) -> tuple[dict | None, list[str]]:
    if not path.is_file():
        return None, [f"{path} was not created."]
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        return None, [f"{path} is not valid JSON: {error}"]
    errors = validate(report)
    return (report if not errors else None), errors


def location(finding: dict) -> str:
    return f"{finding['file']}:{finding['line']}" if finding.get("line") else finding["file"]


def blocking_issues(report: dict, blocking: set[str] | None = None) -> dict[str, list[dict]]:
    """Findings that send code back for rework, per repository."""
    blocking = blocking_severities() if blocking is None else blocking
    issues: dict[str, list[dict]] = {"backend": [], "frontend": []}
    for finding in report["findings"]:
        if finding["severity"] in blocking:
            issues[finding["repository"]].append({
                "id": finding["id"],
                "repository": finding["repository"],
                "severity": finding["severity"],
                "title": finding["title"],
                "evidence": f"At {location(finding)}:\n{finding['evidence']}",
                "recommended_fix": finding["recommended_fix"],
                "source": "code_review",
            })
    return issues


def suggestions(report: dict | None, blocking: set[str] | None = None) -> list[dict]:
    """Findings that don't trigger rework (listed for the human)."""
    blocking = blocking_severities() if blocking is None else blocking
    return [f for f in (report or {}).get("findings", []) if f["severity"] not in blocking]


# ---------------------------------------------------------------------------
# The diff to review (written by the workflow, so the reviewer needs no git)
# ---------------------------------------------------------------------------

def base_commit(worktree: Path, recorded: str | None) -> str:
    """Commit the task branch started from: recorded at `main.py start`, else
    the merge-base with the remote's default branch, else HEAD."""
    if recorded:
        return recorded
    default = git(["symbolic-ref", "--quiet", "refs/remotes/origin/HEAD"], worktree, check=False)
    if default:
        base = git(["merge-base", "HEAD", default], worktree, check=False)
        if base:
            return base
    return git(["rev-parse", "HEAD"], worktree)


def write_diff(worktree: Path, base: str, destination: Path) -> int:
    """Write `base` → working tree (committed + uncommitted + new files). Returns its size."""
    # git_run(...).stdout, not git(): a diff keeps its leading/trailing whitespace
    diff = git_run(["diff", base, "--stat"], worktree).stdout + "\n" + git_run(["diff", base], worktree).stdout
    for name in git(["ls-files", "--others", "--exclude-standard"], worktree).splitlines():
        path = worktree / name
        if not path.is_file():
            continue
        if path.stat().st_size > MAX_UNTRACKED_BYTES:
            diff += f"\nNew file {name}: too large to include ({path.stat().st_size} bytes)\n"
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            diff += f"\nNew binary file {name}\n"
            continue
        body = "".join(f"+{line}\n" for line in text.splitlines())
        diff += f"\ndiff --git a/{name} b/{name}\nnew file (untracked)\n--- /dev/null\n+++ b/{name}\n{body}"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(diff, encoding="utf-8")
    return len(diff.strip())
