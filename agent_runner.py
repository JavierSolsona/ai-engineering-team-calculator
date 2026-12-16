"""Launch a Claude Code agent, interactively or unattended.

Interactive (``unattended = false``): a normal Claude Code session; you exit
it with /exit when the agent is done.

Unattended (``unattended = true``): ``claude -p`` ends by itself when the agent
finishes. There is nobody to approve commands, so permissions are fixed up
front:

- ``--permission-mode acceptEdits``: file edits only inside the agent's
  working folders (cwd + --add-dir); edits elsewhere are denied.
- ``--allowedTools``: per-role command allowlist; anything else is denied.
- ``--disallowedTools``: Git and other dangerous commands, always denied.
- Environment variables listed in ``agents.strip_env`` are removed.

The allowlist limits accidents, not a determined agent: an allowed command
such as ``uv run`` can run any code. The Git/worktree guards in the
orchestrator check the result after every agent.

The agent writes a status file when it finishes. If it reports "blocked",
fails, times out, or hits a usage limit, the workflow pauses and asks you
what to do (open the session interactively, continue, or stop).
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import threading
import uuid
from datetime import datetime
from pathlib import Path

from git_utils import git_snapshot
from team_config import REPOSITORIES, load_config, task_paths

STATUS_SCHEMA = '{"status": "done" | "blocked", "summary": "<what you did>", "questions": ["<only if blocked>"]}'


class AgentStopped(RuntimeError):
    """The user chose to stop the workflow after an agent problem."""


class AgentRunError(RuntimeError):
    """A developer session cannot be opened (unknown task, role or prompt)."""


def role_config(role_key: str, config: dict | None = None) -> dict:
    config = config or load_config()
    return config.get("agents", {}).get("roles", {}).get(role_key, {})


def is_unattended(role_key: str) -> bool:
    return bool(role_config(role_key).get("unattended", False))


def unattended_instructions(status_path: Path, shell_note: str = "") -> str:
    return f"""
UNATTENDED MODE — read carefully:
- Nobody is watching this session or can answer questions while it runs.
- The plan is already approved: do not stop to present a plan or ask for
  confirmation. Proceed with the work.
- Commands outside your allowlist are denied automatically. Do not try to
  work around a denial (other tools, scripts, different paths). If a denied
  command is essential, finish what you can and report it as blocked.
- If you cannot continue without a human decision (unclear requirement,
  missing API contract detail), stop and report it as blocked.{shell_note}
- As your LAST action, write this JSON file with the Write tool:
  {status_path}
  with exactly this shape:
  {STATUS_SCHEMA}
"""


def _agent_env(config: dict) -> dict:
    env = dict(os.environ)
    for name in config.get("agents", {}).get("strip_env", []):
        env.pop(name, None)
    return env


def _base_flags(config: dict, extra_dirs: list[Path]) -> list[str]:
    flags: list[str] = []
    if extra_dirs:
        flags += ["--add-dir", *[str(d) for d in extra_dirs]]
    disallowed = config.get("agents", {}).get("disallowed_tools", [])
    if disallowed:
        flags += ["--disallowedTools", *disallowed]
    return flags


def _run_interactive(prompt: str | None, cwd: Path, extra_dirs: list[Path], config: dict,
                     resume_session: str | None = None) -> None:
    command = ["claude"]
    if resume_session:
        command += ["--resume", resume_session]
    elif prompt is not None:
        command.append(prompt)  # prompt first: the flags below take lists
    command += _base_flags(config, extra_dirs)

    print(f"\nLaunching Claude Code in: {cwd}")
    print("When the agent is done, exit Claude Code (/exit) to continue the workflow.\n")
    result = subprocess.run(command, cwd=cwd, env=_agent_env(config), check=False)
    if result.returncode != 0:
        raise RuntimeError(f"Claude Code exited with status {result.returncode}")


def run_interactive(prompt: str, cwd: Path, extra_dirs: list[Path]) -> None:
    """Interactive session with the same deny rules and environment cleanup."""
    _run_interactive(prompt, cwd, extra_dirs, load_config())


def run_developer(task: str, role: str) -> None:
    """`main.py run`: open one developer interactively in its worktree.

    Uses the prompt written by `main.py start`, the same deny rules and environment
    cleanup as the workflow's agents, and warns if the session changed Git state
    (commit, branch switch, or the original repository touched).
    """
    try:
        paths = task_paths(task)
    except FileNotFoundError as error:
        raise AgentRunError(f"Unknown or incomplete task {task!r}: {error}") from None
    if role not in REPOSITORIES:
        raise AgentRunError(f"Unknown repository role: {role}")

    prompt_file = paths.task_dir / f"{role}-prompt.md"
    if not prompt_file.is_file():
        raise AgentRunError(f"Missing prompt: {prompt_file}")

    worktree = paths.worktree(role)
    print(f"\nLaunching {role} developer (interactive)...")
    print(f"Working directory: {worktree}")

    before = git_snapshot(task)
    try:
        run_interactive(prompt_file.read_text(encoding="utf-8"), worktree, [paths.task_dir])
    finally:
        after = git_snapshot(task)
        changed = [f"{repo}: {key}" for repo in before for key in before[repo]
                   if before[repo][key] != after[repo][key]]
        if changed:
            print("\nWARNING: Git state changed during the session "
                  "(commit, branch switch, or original repository touched):")
            for item in changed:
                print(f"  - {item}")
            print("Nothing was reverted. Inspect with git log / git status.")


def _describe_tool(block: dict) -> str:
    name = block.get("name", "?")
    data = block.get("input") or {}
    detail = (
        data.get("command")
        or data.get("file_path")
        or data.get("pattern")
        or data.get("path")
        or data.get("description")
        or ""
    )
    detail = " ".join(str(detail).split())
    return f"{name} {detail[:110]}".rstrip()


def _stream(process: subprocess.Popen, transcript: Path, label: str) -> dict | None:
    """Copy stream-json events to the transcript, print progress, return the result event."""
    result = None
    with transcript.open("w", encoding="utf-8") as out:
        for line in process.stdout:
            out.write(line)
            out.flush()
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            kind = event.get("type")
            if kind == "assistant":
                for block in event.get("message", {}).get("content", []):
                    if block.get("type") == "tool_use":
                        print(f"  [{label}] {_describe_tool(block)}", flush=True)
                    elif block.get("type") == "text" and block.get("text", "").strip():
                        first = block["text"].strip().splitlines()[0]
                        print(f"  [{label}] » {first[:120]}", flush=True)
            elif kind == "result":
                result = event
    return result


def _kill(process: subprocess.Popen) -> None:
    from application_runner import signals_deferred  # no import cycle at module load

    with signals_deferred():
        _kill_now(process)


def _kill_now(process: subprocess.Popen) -> None:
    if process.poll() is None:
        try:
            os.killpg(process.pid, signal.SIGTERM)
            process.wait(timeout=10)
        except (ProcessLookupError, subprocess.TimeoutExpired):
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


def read_status(status_path: Path) -> dict | None:
    """The agent's status file, or None if it is missing, not JSON, or not a JSON object."""
    if not status_path.is_file():
        return None
    try:
        status = json.loads(status_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    return status if isinstance(status, dict) else None


def _run_unattended(prompt: str, cwd: Path, extra_dirs: list[Path], config: dict,
                    role_key: str, label: str, log_dir: Path, status_path: Path) -> dict:
    settings = role_config(role_key, config)
    timeout = float(config.get("agents", {}).get("timeout_minutes", 60)) * 60
    session_id = str(uuid.uuid4())
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    log_dir.mkdir(parents=True, exist_ok=True)
    transcript = log_dir / f"{stamp}-{role_key}.jsonl"
    stderr_log = log_dir / f"{stamp}-{role_key}.stderr.log"
    status_path.unlink(missing_ok=True)  # our own marker from a previous attempt

    command = [
        "claude", "-p",
        "--permission-mode", "acceptEdits",
        "--output-format", "stream-json", "--verbose",
        "--session-id", session_id,
    ]
    if settings.get("model"):
        command += ["--model", settings["model"]]
    allowed = settings.get("allowed_tools", [])
    if allowed:
        command += ["--allowedTools", *allowed]
    command += _base_flags(config, extra_dirs)

    print(f"\n[{label}] Running unattended in {cwd}")
    print(f"[{label}] Transcript: {transcript}")

    timed_out = threading.Event()
    with stderr_log.open("w", encoding="utf-8") as err:
        process = subprocess.Popen(
            command,
            cwd=cwd,
            env=_agent_env(config),
            stdin=subprocess.PIPE,  # prompt via stdin: no argv length limit
            stdout=subprocess.PIPE,
            stderr=err,
            text=True,
            start_new_session=True,
        )
        timer = threading.Timer(timeout, lambda: (timed_out.set(), _kill(process)))
        timer.start()
        try:
            process.stdin.write(prompt)
            process.stdin.close()
            result = _stream(process, transcript, label)
            process.wait()
        finally:
            timer.cancel()
            _kill(process)  # Ctrl-C / errors: never leave the agent running

    status = read_status(status_path)

    denials = (result or {}).get("permission_denials") or []
    outcome = {
        "session_id": session_id,
        "cwd": str(cwd),
        "transcript": str(transcript),
        "exit_code": process.returncode,
        "timed_out": timed_out.is_set(),
        "result_error": bool(result is None or result.get("is_error")),
        "result_text": (result or {}).get("result", ""),
        "status": status,
        "denied": [
            f"{d.get('tool_name')}: {_denied_target(d)}"
            for d in denials
        ],
    }
    return outcome


def _denied_target(denial: dict) -> str:
    data = denial.get("tool_input") or {}
    return data.get("command") or data.get("file_path") or ""


def _transcript_tail(transcript: str) -> str:
    return Path(transcript).read_text(encoding="utf-8", errors="replace")[-500:]


def _problem(outcome: dict) -> str | None:
    if outcome["timed_out"]:
        return "the agent hit the time limit and was stopped"
    if outcome["result_error"] or outcome["exit_code"] != 0:
        text = outcome["result_text"] or _transcript_tail(outcome["transcript"])
        return f"Claude Code ended with an error (exit {outcome['exit_code']}): {text[:500]}"
    status = outcome["status"]
    if isinstance(status, dict) and status.get("status") == "blocked":
        questions = "\n".join(f"    - {q}" for q in status.get("questions") or [])
        return f"the agent reported it is BLOCKED: {status.get('summary', '')}\n{questions}"
    return None


def run_agent(*, role_key: str, label: str, prompt: str, cwd: Path, extra_dirs: list[Path],
              log_dir: Path, status_path: Path) -> None:
    """Run one agent to completion. Raises AgentStopped if you choose to stop."""
    config = load_config()

    if not role_config(role_key, config).get("unattended", False):
        _run_interactive(prompt, cwd, extra_dirs, config)
        return

    outcome = _run_unattended(prompt, cwd, extra_dirs, config, role_key, label, log_dir, status_path)
    problem = _problem(outcome)

    if outcome["denied"]:
        print(f"\n[{label}] Denied commands (not in the allowlist):")
        for item in outcome["denied"]:
            print(f"    - {item.splitlines()[0][:150] if item else item}")

    if problem is None:
        status = outcome["status"]
        if status is None:
            print(f"\n[{label}] Finished, but wrote no status file. Continuing; tests decide.")
        else:
            print(f"\n[{label}] Done: {status.get('summary', '')[:500]}")
        return

    print("\n" + "=" * 60)
    print(f"{label}: {problem}")
    print(f"Transcript: {outcome['transcript']}")
    print("=" * 60)
    while True:
        answer = input(
            "[o]pen the session interactively, [c]ontinue the workflow, or [s]top? "
        ).strip().lower()
        if answer in {"o", "open"}:
            _run_interactive(None, cwd, extra_dirs, config, resume_session=outcome["session_id"])
            return
        if answer in {"c", "continue"}:
            return
        if answer in {"s", "stop"}:
            raise AgentStopped(f"Stopped by you after {label}: {problem.splitlines()[0]}")
