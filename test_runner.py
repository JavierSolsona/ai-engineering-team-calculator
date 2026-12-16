"""Run the configured automated checks for a task and record real results.

Pass/fail is decided only by command exit codes (including Playwright's
browser assertions), never by an agent's opinion.

Writes into ``tasks/<task>/runs/run-<n>/``:
    test-results.json   machine-readable results
    test-results.md     human-readable summary
    logs/               one log per check and per application

Standalone use:

    uv run python test_runner.py --task calculator-dashboard --run 1
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from application_runner import (
    ApplicationError,
    ApplicationRunner,
    build_env,
    install_signal_handlers,
    run_logged,
    tail,
)
from team_config import load_config, task_paths


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _run_check(check: dict, paths, config: dict, log_dir: Path, timeout: float) -> dict:
    repository = check["repository"]
    worktree = paths.worktree(repository)
    app_env = config.get("applications", {}).get(repository, {}).get("env", {})
    env = build_env(worktree, app_env, check.get("env"))
    log_path = log_dir / f"check-{check['name']}.log"
    log_path.write_text("", encoding="utf-8")

    print(f"[tests] {check['name']}: {' '.join(check['command'])}")
    started = time.monotonic()
    code = run_logged(check["command"], worktree, env, log_path, timeout=timeout)
    duration = round(time.monotonic() - started, 1)
    passed = code == 0
    print(f"[tests] {check['name']}: {'PASS' if passed else f'FAIL (exit {code})'} in {duration}s")

    return {
        "name": check["name"],
        "repository": repository,
        "command": check["command"],
        "exit_code": code,
        "passed": passed,
        "duration_seconds": duration,
        "log": str(log_path),
        "log_tail": "" if passed else tail(log_path, 60),
    }


def _not_run(check: dict, reason: str) -> dict:
    return {
        "name": check["name"],
        "repository": check["repository"],
        "command": check["command"],
        "exit_code": None,
        "passed": False,
        "duration_seconds": 0,
        "log": None,
        "log_tail": reason,
    }


def run_checks(task: str, run_number: int, *, run_setup: bool = True) -> dict:
    config = load_config()
    paths = task_paths(task)
    run_dir = paths.run_dir(run_number)
    log_dir = run_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)

    timeout = float(config.get("qa", {}).get("check_timeout_seconds", 600))
    checks = config.get("checks", [])
    static_checks = [c for c in checks if not c.get("requires_apps")]
    app_checks = [c for c in checks if c.get("requires_apps")]

    results: list[dict] = []
    startup_error: dict | None = None
    started_at = _now()

    # Checks that need the apps also run setup (install deps, migrate).
    # Run that first so static checks see installed dependencies.
    if app_checks or run_setup:
        try:
            with ApplicationRunner(task, log_dir, run_setup=run_setup, config=config) as runner:
                for check in static_checks:
                    results.append(_run_check(check, paths, config, log_dir, timeout))
                for check in app_checks:
                    runner.assert_alive()
                    results.append(_run_check(check, paths, config, log_dir, timeout))
        except ApplicationError as error:
            startup_error = {
                "repository": error.repository,
                "message": str(error),
            }
            print(f"[tests] Application error: {error}", file=sys.stderr)
            done = {r["name"] for r in results}
            # Static checks don't need the apps: still run them.
            for check in static_checks:
                if check["name"] not in done:
                    results.append(_run_check(check, paths, config, log_dir, timeout))
            for check in app_checks:
                if check["name"] not in done:
                    results.append(_not_run(check, "Not run: applications failed to start."))
    else:
        for check in static_checks:
            results.append(_run_check(check, paths, config, log_dir, timeout))

    summary = {
        "task": task,
        "run": run_number,
        "started_at": started_at,
        "finished_at": _now(),
        "passed": startup_error is None and all(r["passed"] for r in results),
        "startup_error": startup_error,
        "checks": results,
    }

    (run_dir / "test-results.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    (run_dir / "test-results.md").write_text(render_markdown(summary), encoding="utf-8")
    return summary


def render_markdown(summary: dict) -> str:
    lines = [
        f"# Automated test results — run {summary['run']}",
        "",
        f"Overall: **{'PASS' if summary['passed'] else 'FAIL'}**",
        "",
    ]
    if summary["startup_error"]:
        lines += [
            f"## Application startup failed ({summary['startup_error']['repository']})",
            "",
            "```text",
            summary["startup_error"]["message"],
            "```",
            "",
        ]
    lines += ["| Check | Repository | Result | Exit | Time | Log |", "|---|---|---|---|---|---|"]
    for r in summary["checks"]:
        result = "PASS" if r["passed"] else ("NOT RUN" if r["exit_code"] is None else "FAIL")
        lines.append(
            f"| {r['name']} | {r['repository']} | {result} | {r['exit_code']} | "
            f"{r['duration_seconds']}s | {r['log'] or '-'} |"
        )
    for r in summary["checks"]:
        if not r["passed"]:
            lines += ["", f"### {r['name']} (failure output)", "", "```text", r["log_tail"], "```"]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Run automated checks for a task")
    parser.add_argument("--task", required=True)
    parser.add_argument("--run", type=int, default=0, help="Run number (0 = manual run)")
    parser.add_argument("--skip-setup", action="store_true")
    args = parser.parse_args()

    install_signal_handlers()
    summary = run_checks(args.task, args.run, run_setup=not args.skip_setup)
    print("\n" + render_markdown(summary))
    sys.exit(0 if summary["passed"] else 1)


if __name__ == "__main__":
    main()
