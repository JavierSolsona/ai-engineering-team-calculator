"""Start the task's backend and frontend from their worktrees, safely.

Two modes per application, chosen automatically:
- Docker: the worktree has the compose file named in [applications.<name>.docker]
  → `docker compose up --build -d --wait`, stopped with `docker compose stop`
  (containers and volumes are kept: the database persists).
- Local: otherwise → the configured `command` as a host process.

- Each process runs in its own process group with stdout/stderr in a log file.
- Readiness is a real HTTP check against the configured health URL.
- Early process exit is detected and reported with the log tail.
- Only processes started here are stopped, always (also on errors/Ctrl-C).
- Nothing is ever deleted or reset (databases included).

Standalone use (start, wait for Ctrl-C, stop):

    uv run python application_runner.py --task calculator-dashboard
"""

from __future__ import annotations

import argparse
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from team_config import is_within, load_config, task_paths

STOP_GRACE_SECONDS = 10
STOP_SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)


class ApplicationError(RuntimeError):
    repository: str | None = None


def tail(path: Path, lines: int = 40) -> str:
    if not path.is_file():
        return "(no log)"
    content = path.read_text(encoding="utf-8", errors="replace").splitlines()
    return "\n".join(content[-lines:]) or "(empty log)"


def build_env(worktree: Path, extra: dict | None, overrides: dict | None = None) -> dict:
    """Process environment for a repository.

    Config defaults (``extra``) apply only when the worktree has no .env file,
    and never override variables already set in the real environment.
    ``overrides`` (e.g. per-check env) always apply.
    """
    env = dict(os.environ)
    # Playwright/Vitest change behavior under CI; we want local behavior
    # (e.g. reuse the Vite server started by this runner).
    env.pop("CI", None)

    if extra and not (worktree / ".env").exists():
        for key, value in extra.items():
            env.setdefault(key, str(value))

    for key, value in (overrides or {}).items():
        env[key] = str(value)

    return env


def port_in_use(url: str) -> bool:
    parsed = urlparse(url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        with socket.create_connection((host, port), timeout=1):
            return True
    except OSError:
        return False


def is_healthy(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=3) as response:
            return 200 <= response.status < 400
    except (urllib.error.URLError, OSError, ValueError):
        return False


def run_logged(command: list[str], cwd: Path, env: dict, log_path: Path, timeout: float) -> int:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as log:
        log.write(f"\n$ {' '.join(command)}\n")
        log.flush()
        process = subprocess.Popen(
            command,
            cwd=cwd,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
        try:
            return process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            log.write(f"\n[runner] Timed out after {timeout:.0f}s; stopping.\n")
            _stop_group(process)
            return -1
        except BaseException:
            _stop_group(process)
            raise


@contextmanager
def signals_deferred():
    """Ignore Ctrl-C/SIGTERM/SIGHUP while cleaning up, then restore the handlers.

    A stop request often arrives twice (Ctrl-C reaches both `uv run` and Python,
    and uv forwards it again). Without this, the second one interrupts the
    cleanup and leaves servers running.
    """
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    previous = {sig: signal.getsignal(sig) for sig in STOP_SIGNALS}
    for sig in STOP_SIGNALS:
        signal.signal(sig, signal.SIG_IGN)
    try:
        yield
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def _stop_group(process: subprocess.Popen) -> None:
    """Stop a process group started with start_new_session=True."""
    with signals_deferred():
        if process.poll() is not None:
            return
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            return
        try:
            process.wait(timeout=STOP_GRACE_SECONDS)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()


@dataclass
class AppSpec:
    name: str
    worktree: Path
    command: list[str]
    health_url: str
    env: dict
    setup: list[list[str]]
    database_check: list[str] | None
    docker: bool = False
    stop_command: list[str] | None = None
    logs_command: list[str] | None = None
    extra_ports: tuple[str, ...] = ()
    up_timeout: float = 900.0


@dataclass
class RunningApp:
    spec: AppSpec
    process: subprocess.Popen | None  # None in Docker mode (containers, not a child process)
    log_path: Path


def _commands(value, where: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(part, str) for part in value):
        raise ApplicationError(f"{where} must be a list of strings in project.toml")
    return value


def docker_mode(app: dict, worktree: Path) -> dict | None:
    """The [applications.<name>.docker] settings if this worktree has the compose file."""
    docker = app.get("docker")
    if not docker:
        return None
    compose_file = docker.get("compose_file", "docker-compose.yml")
    return docker if (worktree / compose_file).is_file() else None


def app_specs(task: str, config: dict | None = None) -> list[AppSpec]:
    config = config or load_config()
    paths = task_paths(task)
    specs = []

    for name, app in config.get("applications", {}).items():
        worktree = paths.worktree(name)
        docker = docker_mode(app, worktree)
        if docker:
            where = f"[applications.{name}.docker]"
            specs.append(
                AppSpec(
                    name=name,
                    worktree=worktree,
                    command=_commands(docker.get("up"), f"{where}.up"),
                    health_url=docker.get("health_url", app["health_url"]),
                    env=app.get("env", {}),
                    setup=docker.get("setup", []),
                    database_check=None,  # the database lives in the compose project
                    docker=True,
                    stop_command=_commands(docker.get("stop"), f"{where}.stop"),
                    logs_command=docker.get("logs"),
                    extra_ports=tuple(docker.get("ports", [])),
                    up_timeout=float(docker.get("up_timeout_seconds", 900)),
                )
            )
            continue
        specs.append(
            AppSpec(
                name=name,
                worktree=worktree,
                command=_commands(app.get("command"), f"[applications.{name}].command"),
                health_url=app["health_url"],
                env=app.get("env", {}),
                setup=app.get("setup", []),
                database_check=app.get("database_check"),
            )
        )

    return specs


class ApplicationRunner:
    """Context manager that starts all configured apps and always stops them."""

    def __init__(
        self,
        task: str,
        log_dir: Path,
        *,
        run_setup: bool = True,
        config: dict | None = None,
    ):
        self.config = config or load_config()
        self.specs = app_specs(task, self.config)
        self.log_dir = log_dir
        self.run_setup = run_setup
        self.timeout = float(self.config.get("qa", {}).get("startup_timeout_seconds", 90))
        self.running: list[RunningApp] = []

    # -- lifecycle -----------------------------------------------------------

    def __enter__(self) -> ApplicationRunner:
        try:
            self.start()
        except BaseException:
            self.stop()
            raise
        return self

    def __exit__(self, *exc) -> None:
        self.stop()

    def start(self) -> None:
        self.log_dir.mkdir(parents=True, exist_ok=True)

        for spec in self.specs:
            for url in (spec.health_url, *spec.extra_ports):
                if port_in_use(url):
                    hint = (" If it's your own Docker stack, stop it with `docker compose stop`."
                            if spec.docker else "")
                    raise ApplicationError(
                        f"{spec.name}: something is already listening on {url}. Stop it first; "
                        f"the runner will not test or stop a process it did not start.{hint}"
                    )

        for spec in self.specs:
            env = build_env(spec.worktree, spec.env)
            try:
                if self.run_setup:
                    self._setup(spec, env)
                if spec.database_check:
                    self._verify_database(spec, env)
                self._start_one(spec, env)
            except ApplicationError as error:
                error.repository = spec.name  # used to route QA rework
                raise

    def stop(self) -> None:
        with signals_deferred():
            for app in reversed(self.running):
                try:
                    if app.spec.docker:
                        self._stop_docker(app)
                        continue
                    print(f"[runner] Stopping {app.spec.name} (pid {app.process.pid})", flush=True)
                    _stop_group(app.process)
                except Exception as error:  # noqa: BLE001 — one failure must not stop the others
                    print(f"[runner] Could not stop {app.spec.name}: {error}", file=sys.stderr)
            self.running.clear()

    # -- steps ---------------------------------------------------------------

    def _setup(self, spec: AppSpec, env: dict) -> None:
        log_path = self.log_dir / f"{spec.name}-setup.log"
        for command in spec.setup:
            print(f"[runner] {spec.name}: {' '.join(command)}")
            code = run_logged(command, spec.worktree, env, log_path, timeout=600)
            if code != 0:
                raise ApplicationError(
                    f"{spec.name} setup failed (exit {code}): {' '.join(command)}\n"
                    f"Log: {log_path}\n{tail(log_path)}"
                )

    def _verify_database(self, spec: AppSpec, env: dict) -> None:
        result = subprocess.run(
            spec.database_check,
            cwd=spec.worktree,
            env=env,
            check=False,
            capture_output=True,
            text=True,
            timeout=120,
        )
        lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
        if result.returncode != 0 or not lines:
            raise ApplicationError(
                f"{spec.name}: database check failed (exit {result.returncode}).\n"
                f"{result.stderr[-2000:]}"
            )

        db_path = Path(lines[-1])
        if not db_path.is_absolute():
            db_path = spec.worktree / db_path

        if not is_within(db_path, spec.worktree):
            raise ApplicationError(
                f"{spec.name}: the database ({db_path}) is outside the task worktree "
                f"({spec.worktree}). Refusing to run against a shared database."
            )
        print(f"[runner] {spec.name}: database {db_path} (inside worktree)")

    def _start_docker(self, spec: AppSpec, env: dict) -> None:
        log_path = self.log_dir / f"{spec.name}.log"
        print(f"[runner] Starting {spec.name} with Docker: {' '.join(spec.command)}")
        # Registered first, so the containers are stopped even if `up` fails halfway.
        self.running.append(RunningApp(spec, None, log_path))
        code = run_logged(spec.command, spec.worktree, env, log_path, timeout=spec.up_timeout)
        if code != 0:
            self._docker_logs(spec, env, log_path)
            raise ApplicationError(
                f"{spec.name}: {' '.join(spec.command)} failed (exit {code}).\n"
                f"Log: {log_path}\n{tail(log_path)}"
            )
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            if is_healthy(spec.health_url):
                print(f"[runner] {spec.name} is ready at {spec.health_url} (Docker)")
                return
            time.sleep(1)
        self._docker_logs(spec, env, log_path)
        raise ApplicationError(
            f"{spec.name} containers started but {spec.health_url} is not healthy "
            f"after {self.timeout:.0f}s.\nLog: {log_path}\n{tail(log_path)}"
        )

    def _docker_logs(self, spec: AppSpec, env: dict, log_path: Path) -> None:
        if spec.logs_command:
            run_logged(spec.logs_command, spec.worktree, env, log_path, timeout=60)

    def _stop_docker(self, app: RunningApp) -> None:
        spec = app.spec
        env = build_env(spec.worktree, spec.env)
        self._docker_logs(spec, env, app.log_path)  # keep the container output in the run log
        print(f"[runner] Stopping {spec.name}: {' '.join(spec.stop_command)}", flush=True)
        code = run_logged(spec.stop_command, spec.worktree, env, app.log_path, timeout=120)
        if code != 0:
            print(f"[runner] `{' '.join(spec.stop_command)}` failed (exit {code}); "
                  f"see {app.log_path}", file=sys.stderr)

    def _start_one(self, spec: AppSpec, env: dict) -> None:
        if spec.docker:
            return self._start_docker(spec, env)
        log_path = self.log_dir / f"{spec.name}.log"
        log = log_path.open("a", encoding="utf-8")
        log.write(f"\n$ {' '.join(spec.command)}\n")
        log.flush()

        print(f"[runner] Starting {spec.name}: {' '.join(spec.command)}")
        process = subprocess.Popen(
            spec.command,
            cwd=spec.worktree,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
        log.close()  # the child keeps its own handle
        self.running.append(RunningApp(spec, process, log_path))

        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            code = process.poll()
            if code is not None:
                raise ApplicationError(
                    f"{spec.name} exited early with status {code}.\n"
                    f"Log: {log_path}\n{tail(log_path)}"
                )
            if is_healthy(spec.health_url):
                print(f"[runner] {spec.name} is ready at {spec.health_url}")
                return
            time.sleep(1)

        raise ApplicationError(
            f"{spec.name} did not become healthy at {spec.health_url} "
            f"within {self.timeout:.0f}s.\nLog: {log_path}\n{tail(log_path)}"
        )

    def assert_alive(self) -> None:
        """Raise ApplicationError, naming the app's repository, if an app died."""
        for app in self.running:
            if app.spec.docker:
                if not is_healthy(app.spec.health_url):
                    error = ApplicationError(
                        f"{app.spec.name} (Docker) is no longer healthy at {app.spec.health_url}.\n"
                        f"{tail(app.log_path)}"
                    )
                    error.repository = app.spec.name  # used to route QA rework, as at startup
                    raise error
                continue
            if app.process.poll() is not None:
                error = ApplicationError(
                    f"{app.spec.name} stopped unexpectedly (status {app.process.returncode}).\n"
                    f"{tail(app.log_path)}"
                )
                error.repository = app.spec.name  # used to route QA rework, as at startup
                raise error


def stop_compose_stacks(task: str) -> list[str]:
    """Stop the Docker stacks of a task's worktrees (keeps containers and volumes).

    Used after a developer agent, so containers it left running don't block the
    test runner's ports. Returns the names of the stacks that were stopped.
    """
    stopped = []
    for spec in app_specs(task):
        if not spec.docker:
            continue
        log_path = task_paths(task).task_dir / "agent-logs" / f"{spec.name}-compose-stop.log"
        code = run_logged(spec.stop_command, spec.worktree, build_env(spec.worktree, spec.env),
                          log_path, timeout=120)
        if code == 0:
            stopped.append(spec.name)
        else:
            print(f"[runner] Could not stop the {spec.name} Docker stack (exit {code}); see {log_path}")
    return stopped


def install_signal_handlers() -> None:
    """Make Ctrl-C / SIGTERM / SIGHUP shut down cleanly, exactly once.

    The first stop signal turns into KeyboardInterrupt (Ctrl-C) or SystemExit,
    so every `with`/`finally` block runs and stops the processes it started.
    Further stop signals are ignored from that moment on: a stop request often
    arrives twice (`uv run` forwards it to Python, and Ctrl-C reaches both), and
    a second one would abort the cleanup and leave servers running. Cleanup is
    time-limited (SIGKILL after a grace period), so it cannot hang.
    """

    def handler(signum, _frame):
        for sig in STOP_SIGNALS:
            signal.signal(sig, signal.SIG_IGN)
        if signum == signal.SIGINT:
            raise KeyboardInterrupt
        raise SystemExit(128 + signum)

    for sig in STOP_SIGNALS:
        signal.signal(sig, handler)


def main() -> None:
    parser = argparse.ArgumentParser(description="Start the task's applications")
    parser.add_argument("--task", required=True)
    parser.add_argument("--skip-setup", action="store_true", help="Skip install/migrate")
    args = parser.parse_args()

    install_signal_handlers()
    log_dir = task_paths(args.task).task_dir / "logs" / "manual"

    try:
        with ApplicationRunner(args.task, log_dir, run_setup=not args.skip_setup) as runner:
            print("\nApplications are running. Press Ctrl-C to stop.")
            for app in runner.running:
                mode = " (Docker)" if app.spec.docker else ""
                print(f"  {app.spec.name}{mode}: {app.spec.health_url}  (log: {app.log_path})")
            while True:
                runner.assert_alive()
                time.sleep(2)
    except KeyboardInterrupt:
        print("\nStopped.")
    except ApplicationError as error:
        print(f"\nERROR: {error}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
