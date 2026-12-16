"""Structured QA report: schema, validation, and merging with test results."""

from __future__ import annotations

import json
from pathlib import Path

REPOSITORIES = {"backend", "frontend"}
SEVERITIES = {"critical", "major", "minor"}
BLOCKING = {"critical", "major"}

SCHEMA_DESCRIPTION = """
{
  "verdict": "pass" | "fail",
  "summary": "<one paragraph>",
  "issues": [
    {
      "id": "QA-1",
      "repository": "backend" | "frontend",
      "severity": "critical" | "major" | "minor",
      "title": "<short title>",
      "evidence": "<file paths, failing command/test, observed vs expected>",
      "recommended_fix": "<what the developer should change>"
    }
  ]
}

Rules:
- "verdict" is "fail" if any issue is critical or major.
- Every issue must name exactly one repository: the one that must change.
- Use an empty "issues" list when there are none.
""".strip()


REVIEW_STATUSES = {"fixed", "not_fixed", "needs_answer"}

REVIEW_SCHEMA_DESCRIPTION = """
Review rounds only: add a "review_comments" list with one entry for EVERY
review comment id listed in the prompt:

  "review_comments": [
    {
      "id": "R-B1",
      "status": "fixed" | "not_fixed" | "needs_answer",
      "note": "<what changed, what is missing, or what the author must answer>"
    }
  ]

- "fixed": the requested change is in the code and works.
- "not_fixed": the change is missing, incomplete, or wrong.
- "needs_answer": no code change is right (a question, or a justified
  disagreement explained by the developer); the PR author must reply.
""".strip()


def validate(report: object, review_ids: list[str] | None = None) -> list[str]:
    errors: list[str] = []
    if not isinstance(report, dict):
        return ["Top level must be a JSON object."]

    if review_ids:
        entries = report.get("review_comments")
        if not isinstance(entries, list):
            errors.append('"review_comments" must be a list (this is a review round).')
        else:
            seen = set()
            for index, entry in enumerate(entries):
                where = f"review_comments[{index}]"
                if not isinstance(entry, dict):
                    errors.append(f"{where} must be an object.")
                    continue
                if entry.get("status") not in REVIEW_STATUSES:
                    errors.append(f"{where}.status must be one of {sorted(REVIEW_STATUSES)}.")
                if not isinstance(entry.get("note"), str) or not entry["note"].strip():
                    errors.append(f"{where}.note must be a non-empty string.")
                seen.add(entry.get("id"))
            missing = [i for i in review_ids if i not in seen]
            if missing:
                errors.append(f'"review_comments" is missing ids: {", ".join(missing)}.')

    if report.get("verdict") not in {"pass", "fail"}:
        errors.append('"verdict" must be "pass" or "fail".')
    if not isinstance(report.get("summary"), str) or not report["summary"].strip():
        errors.append('"summary" must be a non-empty string.')

    issues = report.get("issues")
    if not isinstance(issues, list):
        return errors + ['"issues" must be a list.']

    for index, issue in enumerate(issues):
        where = f"issues[{index}]"
        if not isinstance(issue, dict):
            errors.append(f"{where} must be an object.")
            continue
        for key in ("id", "title", "evidence", "recommended_fix"):
            if not isinstance(issue.get(key), str) or not issue[key].strip():
                errors.append(f'{where}.{key} must be a non-empty string.')
        if issue.get("repository") not in REPOSITORIES:
            errors.append(f'{where}.repository must be "backend" or "frontend".')
        if issue.get("severity") not in SEVERITIES:
            errors.append(f'{where}.severity must be one of {sorted(SEVERITIES)}.')

    blocking = [i for i in issues if isinstance(i, dict) and i.get("severity") in BLOCKING]
    if blocking and report.get("verdict") == "pass":
        errors.append('"verdict" cannot be "pass" while critical/major issues are listed.')

    return errors


def load(path: Path, review_ids: list[str] | None = None) -> tuple[dict | None, list[str]]:
    if not path.is_file():
        return None, [f"{path} was not created."]
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        return None, [f"{path} is not valid JSON: {error}"]
    errors = validate(report, review_ids)
    return (report if not errors else None), errors


def rework_target(issues: dict[str, list[dict]], scope: list[str]) -> str | None:
    """Repository to send back for rework: the first in scope (backend first) that has
    blocking issues, or None if none has (then rework would have nothing to fix)."""
    return next((repository for repository in scope if issues.get(repository)), None)


def decide(test_results: dict, report: dict) -> dict:
    """Combine real test outcomes with the QA report.

    QA can add failures but can never turn a failed command into a pass.
    Returns {"passed", "issues": {"backend": [...], "frontend": [...]},
    "environment_issues": [...]}.
    """
    issues: dict[str, list[dict]] = {"backend": [], "frontend": []}
    environment: list[dict] = []

    startup = test_results.get("startup_error")
    if startup:
        issue = {
            "id": "TEST-startup",
            "repository": startup.get("repository"),
            "severity": "critical",
            "title": "Application failed to start or stopped during the checks",
            "evidence": startup["message"],
            "recommended_fix": "Make the application start and pass its health check.",
            "source": "automated",
        }
        issues.get(issue["repository"], environment).append(issue)

    for check in test_results.get("checks", []):
        if check["passed"] or check["exit_code"] is None:
            continue
        issues[check["repository"]].append(
            {
                "id": f"TEST-{check['name']}",
                "repository": check["repository"],
                "severity": "critical",
                "title": f"Automated check failed: {check['name']} (exit {check['exit_code']})",
                "evidence": f"Command: {' '.join(check['command'])}\nLog: {check['log']}\n"
                f"{check['log_tail']}",
                "recommended_fix": "Fix the code (or the test, if the test is wrong) "
                "so this command exits 0.",
                "source": "automated",
            }
        )

    for issue in report["issues"]:
        if issue["severity"] in BLOCKING:
            issues[issue["repository"]].append({**issue, "source": "qa"})

    passed = (
        test_results.get("passed", False)
        and report["verdict"] == "pass"
        and not any(issues.values())
        and not environment
    )
    return {"passed": passed, "issues": issues, "environment_issues": environment}
