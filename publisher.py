"""Publish a task's reviewed work: commit as you, push, create a draft PR.

    uv run python main.py publish --task <task> [--only backend|frontend] [--manual] [--base BRANCH]

Before anything else:
- no workflow run may be unfinished;
- if your changes are newer than the last test run, you're offered to run all
  checks now, so the PR's Testing section describes the code being published.

Then, for each repository (backend first):
1. Checks: the worktree is on the task's branch, your Git identity is
   configured (no made-up user@hostname), and no sensitive file (.env, keys,
   databases, ...) would be committed.
2. AI draft (text-only Claude call, no tools) of the commit message and, if the
   branch has no open PR yet, the PR title plus Summary/Changes. It sees only
   the diff, the feature request and the repo's commit history; it follows the
   repo's convention (Conventional Commits here) and adds no AI attribution.
   The PR's "Testing" and "Known issues" sections are generated from the real
   test results and the latest review summary, never by the AI.
3. You edit everything in your editor ($VISUAL / $EDITOR / nano / vi).
4. One confirmation, then: `git add -A`, `git commit` (your identity, your
   hooks), `git push -u origin <branch>`, and `gh pr create --draft` if the
   branch has no open PR. If it has one, the push updates it.

After a review round, it can also post one update comment on the existing PR
(the round's results; you edit it first, and an empty comment posts nothing).
That comment carries a hidden marker, so later review rounds don't read it as
feedback. It never merges, never marks a PR ready, never replies in review
threads, never uses --no-verify, and strips any Co-Authored-By / "Generated
with" lines.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

from git_utils import tracked_changes, untracked_files
from team_config import REPOSITORIES, load_config, task_paths

MAX_DIFF_CHARS = 60_000
SENSITIVE = re.compile(
    r"(^|/)(\.env(\.(?!example$)[^/]*)?|[^/]*\.(pem|key|p12|pfx|sqlite3?|db)|"
    r"id_(rsa|ed25519|ecdsa)[^/]*|[^/]*credentials[^/]*\.(json|ya?ml|txt)|"
    r"secrets?\.(json|ya?ml|txt|env))$",
    re.IGNORECASE,
)
LOCKFILES = ("uv.lock", "pnpm-lock.yaml", "package-lock.json", "yarn.lock")
ATTRIBUTION = re.compile(
    r"^\s*(co-authored-by:.*(claude|anthropic).*|.*generated with \[?claude.*|🤖.*)$",
    re.IGNORECASE,
)

COMMIT = "----- COMMIT MESSAGE (first line = subject) -----"
TITLE = "----- PR TITLE (one line) -----"
BODY = "----- PR DESCRIPTION (markdown) -----"
COMMENT = "----- PR UPDATE COMMENT (markdown; posted on the PR after the push; empty = no comment) -----"
INFO = "----- INFO (ignored) -----"
COMMITS_TOKEN = "{commits}"
ANNOUNCED = "announced-reviews.json"
STATUS_TEXT = {
    "fixed": "Fixed",
    "needs_answer": "Not changed, I'll reply in the thread",
    "not_fixed": "Still open",
    None: "Not verified",
}


class PublishError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def run(command: list[str], cwd: Path, *, check: bool = True, capture: bool = True) -> str:
    result = subprocess.run(command, cwd=cwd, text=True, capture_output=capture, check=False)
    if check and result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip() if capture else ""
        raise PublishError(f"`{' '.join(command[:3])} …` failed (exit {result.returncode}).\n{detail}")
    return (result.stdout or "").strip() if capture else ""


def ask(question: str) -> bool:
    return input(f"{question} [y/N]: ").strip().lower() in {"y", "yes"}


def strip_attribution(text: str) -> str:
    lines = [line for line in text.splitlines() if not ATTRIBUTION.match(line)]
    return "\n".join(lines).strip()


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------


def unfinished_runs(task: str) -> list[str]:
    import sqlite3

    from langgraph.checkpoint.sqlite import SqliteSaver

    from orchestrator import STATE_DIR, build_workflow, describe_thread

    database = STATE_DIR / f"{task}.sqlite"
    if not database.exists():
        return []
    connection = sqlite3.connect(database, check_same_thread=False)
    try:
        saver = SqliteSaver(connection)
        workflow = build_workflow(saver)
        threads = sorted({c.config["configurable"]["thread_id"] for c in saver.list(None)})
        return [
            describe_thread(t) for t in threads
            if workflow.get_state({"configurable": {"thread_id": t}}).next
        ]
    finally:
        connection.close()


def latest_summary(task_dir: Path) -> tuple[Path | None, str | None]:
    """The most recent final review (feature run or review round) and its outcome."""
    candidates = [task_dir / "final-review.md", *task_dir.glob("reviews/review-*/final-review.md")]
    existing = [p for p in candidates if p.is_file()]
    if not existing:
        return None, None
    latest = max(existing, key=lambda p: p.stat().st_mtime)
    match = re.search(r"Outcome: \*\*(PASSED|NOT PASSED)\*\*", latest.read_text(encoding="utf-8"))
    return latest, match.group(1) if match else None


def latest_test_results(task_dir: Path) -> tuple[Path | None, dict | None]:
    """test-results.json of the highest-numbered run (workflow or publish check)."""
    runs = [
        (int(m.group(1)), p / "test-results.json")
        for p in (task_dir / "runs").glob("run-*")
        if (m := re.fullmatch(r"run-(\d+)", p.name)) and (p / "test-results.json").is_file()
    ]
    if not runs:
        return None, None
    path = max(runs)[1]
    return path, json.loads(path.read_text(encoding="utf-8"))


def newest_change(worktree: Path) -> float:
    """Modification time of the most recently changed uncommitted file (0 if none)."""
    times = []
    for entry in changed_files(worktree):
        path = worktree / entry.split("\t")[-1]
        if path.exists():
            times.append(path.stat().st_mtime)
    return max(times, default=0.0)


def testing_section(results_path: Path | None, results: dict | None, repository: str) -> str:
    """## Testing, built from the real test results (never written by the AI)."""
    if not results:
        return "## Testing\n\nNo automated test results were found for this task.\n"
    when = results.get("finished_at", "?")
    lines = [
        "## Testing",
        "",
        f"Automated checks from the task's test run {results.get('run')} ({when}), "
        f"overall: **{'pass' if results.get('passed') else 'FAIL'}**.",
        "",
        "| Check | Repository | Result |",
        "|---|---|---|",
    ]
    for check in results.get("checks", []):
        result = "pass" if check["passed"] else ("not run" if check["exit_code"] is None else "FAIL")
        lines.append(f"| {check['name']} | {check['repository']} | {result} |")
    if results.get("startup_error"):
        lines += ["", f"Application startup failed: {results['startup_error']['message'].splitlines()[0]}"]
    return "\n".join(lines) + "\n"


def known_issues_section(summary: Path | None) -> str:
    """## Known issues, copied from the latest review summary (never written by the AI)."""
    if not summary:
        return ""
    text = summary.read_text(encoding="utf-8")
    items = []
    for heading in ("## Outstanding blocking issues", "## FOLLOW-UP REQUIRED"):
        if heading in text:
            block = text.split(heading, 1)[1].split("\n## ", 1)[0].strip()
            if block and block != "None.":
                items.append(block)
    return ("## Known issues\n\n" + "\n\n".join(items) + "\n") if items else ""


def changed_files(worktree: Path) -> list[str]:
    return tracked_changes(worktree) + [f"A\t{name}" for name in untracked_files(worktree)]


def remote_state(worktree: Path, branch: str) -> dict:
    """Is the branch on origin, and how many local commits aren't pushed?"""
    on_remote = bool(run(["git", "ls-remote", "--heads", "origin", branch], worktree))
    upstream = subprocess.run(
        ["git", "rev-parse", "--abbrev-ref", "@{u}"], cwd=worktree, capture_output=True, text=True, check=False
    )
    ahead = None
    if upstream.returncode == 0:
        ahead = int(run(["git", "rev-list", "--count", "@{u}..HEAD"], worktree))
    return {"on_remote": on_remote, "has_upstream": upstream.returncode == 0, "ahead": ahead}


def open_pr(worktree: Path, repo: str, branch: str) -> dict | None:
    found = json.loads(run(
        ["gh", "pr", "list", "--repo", repo, "--head", branch, "--state", "open",
         "--json", "number,url,isDraft"],
        worktree,
    ))
    return found[0] if found else None


# ---------------------------------------------------------------------------
# AI draft
# ---------------------------------------------------------------------------


def diff_text(worktree: Path) -> str:
    exclude = [f":(exclude){name}" for name in LOCKFILES]
    diff = run(["git", "diff", "HEAD", "--stat"], worktree) + "\n\n"
    diff += run(["git", "diff", "HEAD", "--patch", "--", ".", *exclude], worktree)
    for name in untracked_files(worktree):
        path = worktree / name
        if SENSITIVE.search(name) or not path.is_file() or path.stat().st_size > 50_000:
            diff += f"\n\nNew file {name} (content not shown)"
            continue
        try:
            diff += f"\n\nNew file {name}:\n" + path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            diff += f"\n\nNew binary file {name}"
    if len(diff) > MAX_DIFF_CHARS:
        diff = diff[:MAX_DIFF_CHARS] + "\n\n[diff truncated]"
    return diff


def draft(task: str, repository: str, worktree: Path, summary: Path | None, need_pr: bool) -> dict:
    paths = task_paths(task)
    config = load_config()
    history = run(["git", "log", "--oneline", "-15"], worktree)
    feature = (paths.task_dir / "feature.md").read_text(encoding="utf-8")
    review = summary.read_text(encoding="utf-8") if summary else "(no summary)"
    fields = '"commit_message"' + (', "pr_title", "pr_summary"' if need_pr else "")

    prompt = f"""
You write Git commit messages and pull request descriptions for a developer.
Output ONLY one JSON object with the keys {fields}. No other text.

Rules:
- Follow this repository's commit convention, as seen in its history below.
  If it uses Conventional Commits (type(scope): subject), you must too, with
  one of: feat, fix, docs, style, refactor, perf, test, build, ci, chore, revert.
- Subject line: imperative, at most 72 characters, no trailing period.
- Body (optional): blank line after the subject, then short lines (<= 100
  characters) explaining what changed and why. No file-by-file list.
- Never add Co-Authored-By lines, "Generated with" lines, emojis, or any
  mention of AI, Claude, or tools that wrote the code.
- State only facts you can see in the DIFF. Do not mention tests, test
  results, reviews, review feedback, or known issues: those sections are
  added automatically from real results. Do not guess motivations the diff
  and the feature request don't show.
{'''- pr_title: same style as the commit subject.
- pr_summary: markdown with exactly two sections: "## Summary" (2-4 bullets:
  what this PR does) and "## Changes" (short bullets by area). Nothing else.''' if need_pr else ''}

Repository: {repository}
Task: {task}

FEATURE REQUEST:
{feature}

CONTEXT ONLY (do not summarize it; it may describe an earlier state of the code):
{review}

RECENT COMMITS (style reference):
{history}

DIFF TO COMMIT:
{diff_text(worktree)}
"""
    command = ["claude", "-p", "--tools", "", "--no-session-persistence", "--output-format", "json"]
    model = config.get("publish", {}).get("model")
    if model:
        command += ["--model", model]

    print(f"[{repository}] Drafting the commit message{' and PR' if need_pr else ''} with Claude…")
    env = dict(os.environ)
    for name in config.get("agents", {}).get("strip_env", []):
        env.pop(name, None)
    with tempfile.TemporaryDirectory() as empty_dir:  # nothing to see, nothing to touch
        result = subprocess.run(
            command, input=prompt, cwd=empty_dir, env=env, text=True,
            capture_output=True, timeout=300, check=False,
        )
    if result.returncode != 0:
        raise PublishError(f"Claude draft failed (exit {result.returncode}): {result.stderr.strip()[:500]}")

    text = json.loads(result.stdout).get("result", "")
    match = re.search(r"\{.*\}", text, re.DOTALL)
    try:
        data = json.loads(match.group(0)) if match else None
    except json.JSONDecodeError:
        data = None
    if not isinstance(data, dict) or not isinstance(data.get("commit_message"), str):
        raise PublishError("The AI draft was not valid JSON. Run again, or use --manual.")
    return {key: strip_attribution(str(data.get(key, ""))) for key in ("commit_message", "pr_title", "pr_summary")}


# ---------------------------------------------------------------------------
# PR update comment (built from files, never by the AI)
# ---------------------------------------------------------------------------


def pr_has_review_activity(worktree: Path, repo: str, number: int) -> bool:
    data = json.loads(run(
        ["gh", "pr", "view", str(number), "--repo", repo, "--json", "reviews,comments"], worktree
    ))
    return bool(data.get("reviews") or data.get("comments"))


def announced(task_dir: Path) -> dict:
    path = task_dir / "publish" / ANNOUNCED
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def mark_announced(task_dir: Path, repository: str, rounds: list[int]) -> None:
    data = announced(task_dir)
    data[repository] = sorted(set(data.get(repository, [])) | set(rounds))
    path = task_dir / "publish" / ANNOUNCED
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def unannounced_rounds(task_dir: Path, repository: str) -> list[dict]:
    """Review rounds with comments for this repository not yet reported on the PR."""
    done = set(announced(task_dir).get(repository, []))
    rounds = []
    for path in task_dir.glob("reviews/review-*/review-result.json"):
        result = json.loads(path.read_text(encoding="utf-8"))
        items = [i for i in result.get("items", []) if i.get("repository") == repository]
        if items and result.get("round") not in done:
            rounds.append({**result, "items": items})
    return sorted(rounds, key=lambda r: r["round"])


def tests_line(results: dict | None) -> str:
    if not results:
        return "**Tests:** no automated results available."
    checks = results.get("checks", [])
    passed = [c for c in checks if c["passed"]]
    when = str(results.get("finished_at", ""))[:16].replace("T", " ")
    if len(passed) == len(checks) and not results.get("startup_error"):
        return f"**Tests** (run {results.get('run')}, {when} UTC): all {len(checks)} checks pass."
    failing = ", ".join(c["name"] for c in checks if not c["passed"])
    return (f"**Tests** (run {results.get('run')}, {when} UTC): "
            f"{len(passed)} of {len(checks)} checks pass; not passing: {failing}.")


def comment_draft(rounds: list[dict], results: dict | None) -> str:
    lines = [f"Pushed:\n{COMMITS_TOKEN}", ""]
    for r in rounds:
        lines.append(f"**Review feedback** (round {r['round']})")
        for item in r["items"]:
            title = item["title"].replace("[", "(").replace("]", ")")
            link = f"[{title}]({item['url']})" if item.get("url") else title
            lines.append(f"- {STATUS_TEXT.get(item.get('status'), 'Not verified')}: {link}")
        lines.append("")
    lines.append(tests_line(results))
    return "\n".join(lines)


def pushed_commits(worktree: Path, branch: str) -> str:
    log = run(["git", "log", "--format=- `%h` %s", f"origin/{branch}..HEAD"], worktree, check=False)
    # Nothing new to push (you pushed yourself): name the commit the PR is at.
    return log or run(["git", "log", "-1", "--format=- `%h` %s"], worktree)


# ---------------------------------------------------------------------------
# Editing
# ---------------------------------------------------------------------------


def editor_command() -> list[str]:
    for candidate in (os.environ.get("VISUAL"), os.environ.get("EDITOR"), "nano", "vi"):
        if candidate and shutil.which(shlex.split(candidate)[0]):
            return shlex.split(candidate)
    raise PublishError("No editor found. Set $EDITOR (for example: export EDITOR=nano).")


def edit(path: Path, texts: dict, need_pr: bool, info: list[str], with_comment: bool = False) -> dict:
    parts = [COMMIT, texts.get("commit_message", ""), ""]
    if need_pr:
        parts += [TITLE, texts.get("pr_title", ""), "", BODY, texts.get("pr_body", ""), ""]
    if with_comment:
        parts += [COMMENT, texts.get("comment", ""), ""]
    parts += [INFO, *info, ""]
    path.write_text("\n".join(parts), encoding="utf-8")

    subprocess.run([*editor_command(), str(path)], check=False)

    content = path.read_text(encoding="utf-8").split(INFO)[0]

    def section(start: str, end: str | None) -> str:
        if start not in content:
            return ""
        after = content.split(start, 1)[1]
        return (after.split(end, 1)[0] if end and end in after else after).strip()

    after_commit = TITLE if need_pr else (COMMENT if with_comment else None)
    edited = {
        "commit_message": strip_attribution(section(COMMIT, after_commit)),
        "pr_title": strip_attribution(section(TITLE, BODY)).splitlines()[0] if need_pr and section(TITLE, BODY) else "",
        "pr_body": strip_attribution(section(BODY, None)) if need_pr else "",
        "comment": strip_attribution(section(COMMENT, None)) if with_comment else "",
    }
    if not edited["commit_message"]:
        raise PublishError("Empty commit message: nothing was done.")
    if need_pr and not edited["pr_title"]:
        raise PublishError("Empty PR title: nothing was done.")
    return edited


# ---------------------------------------------------------------------------
# Main flow
# ---------------------------------------------------------------------------


def publish_repository(task: str, repository: str, *, manual: bool, base: str | None,
                       results_path: Path | None, results: dict | None,
                       comment: bool = True) -> None:
    paths = task_paths(task)
    worktree = paths.worktree(repository)
    branch = paths.manifest["repositories"][repository]["branch"]
    current = run(["git", "branch", "--show-current"], worktree)

    print("\n" + "=" * 60)
    print(f"PUBLISH {repository} — {worktree}")
    print("=" * 60)

    if current != branch:
        raise PublishError(f"{worktree} is on branch {current!r}, expected {branch!r}.")

    # Commits must be yours: refuse Git's made-up identity (user@hostname).
    author_name = run(["git", "config", "user.name"], worktree, check=False)
    author_email = run(["git", "config", "user.email"], worktree, check=False)
    if not author_name or not author_email:
        raise PublishError(
            f"No Git identity is configured for {worktree}, so Git would invent one "
            "from your username and hostname. Set yours first, for example:\n"
            '  git config --global user.name "Your Name"\n'
            '  git config --global user.email "you@example.com"'
        )

    from pr_review import github_repo

    owner, name = github_repo(worktree)
    repo = f"{owner}/{name}"
    files = changed_files(worktree)
    remote = remote_state(worktree, branch)
    pr = open_pr(worktree, repo, branch)
    need_commit = bool(files)
    need_push = need_commit or not remote["on_remote"] or bool(remote["ahead"])
    need_pr = pr is None

    # A PR update comment: only for an existing PR that has review activity.
    rounds: list[dict] = []
    want_comment = False
    if comment and pr is not None:
        rounds = unannounced_rounds(paths.task_dir, repository)
        want_comment = bool(rounds) or (need_push and pr_has_review_activity(worktree, repo, pr["number"]))

    if not (need_commit or need_push or need_pr or rounds):
        print(f"Nothing to publish: no changes, everything pushed, PR open: {pr['url']}")
        return

    sensitive = [f for f in files if SENSITIVE.search(f.split("\t")[-1])]
    if sensitive:
        print("\nWARNING: these files look sensitive (secrets, keys, databases):")
        for item in sensitive:
            print(f"  {item}")
        print("They are NOT git-ignored, so they would be committed.")
        if input('Type "include" to commit them anyway, anything else to stop: ').strip() != "include":
            raise PublishError("Stopped. Add them to .gitignore (or remove them) and run again.")

    summary, outcome = latest_summary(paths.task_dir)
    print(f"Branch: {branch}  |  Changed files: {len(files)}  |  "
          f"PR: {pr['url'] if pr else 'none yet (a draft PR will be created)'}")

    texts: dict = {"commit_message": "", "pr_title": "", "pr_summary": "## Summary\n\n- \n\n## Changes\n\n- "}
    if need_commit or need_pr or want_comment:
        if not manual and (need_commit or need_pr):
            texts = draft(task, repository, worktree, summary, need_pr)
        # Facts come from files, not from the AI:
        texts["pr_body"] = "\n\n".join(part.strip() for part in (
            texts.get("pr_summary", ""),
            testing_section(results_path, results, repository),
            known_issues_section(summary),
        ) if part.strip())
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        edit_path = paths.task_dir / "publish" / f"{stamp}-{repository}.md"
        edit_path.parent.mkdir(parents=True, exist_ok=True)
        info = [
            f"Repository: {repo}   Branch: {branch}",
            f"Latest outcome: {outcome or 'unknown'} ({summary or 'no summary'})",
            "Files to commit:" if files else "No uncommitted changes (only push / PR).",
            *[f"  {f}" for f in files],
        ]
        if want_comment:
            texts["comment"] = comment_draft(rounds, results)
            info.append(f"PR comment: {COMMITS_TOKEN} is replaced by the list of pushed commits. "
                        "Empty the section to post no comment.")
        if not need_commit:
            texts["commit_message"] = "(no commit needed: leave as is)"
        print(f"Opening your editor: {edit_path}")
        texts = edit(edit_path, texts, need_pr, info, with_comment=want_comment)

    print("\n" + "-" * 60)
    if need_commit:
        print(f"Author: {author_name} <{author_email}>")
        print("Commit message:\n  " + texts["commit_message"].replace("\n", "\n  "))
        print(f"Files: {len(files)}")
    if need_push:
        print(f"Push: {branch} → origin")
    if need_pr:
        print(f"Draft PR: {texts['pr_title']}  (into {base or 'the default branch'})")
    else:
        print(f"Existing PR (updated by the push): {pr['url']}")
    post_comment = want_comment and bool(texts.get("comment"))
    if post_comment:
        print(f"Comment on PR #{pr['number']} (as you):\n  " + texts["comment"].replace("\n", "\n  "))
    elif want_comment:
        print("No PR comment (section left empty).")
    print("-" * 60)

    steps = [s for s, on in (("Commit", need_commit), ("push", need_push),
                             ("create the draft PR", need_pr),
                             (f"comment on PR #{pr['number'] if pr else ''}", post_comment)) if on]
    if not steps:
        # Only the update comment was pending and you emptied it: nothing to do, and the
        # rounds count as announced so the same comment is not offered again.
        if rounds:
            mark_announced(paths.task_dir, repository, [r["round"] for r in rounds])
        print("Nothing to commit, push or post.")
        return
    question = ", ".join(steps[:-1]) + (" and " if len(steps) > 1 else "") + steps[-1]
    if not ask(question[0].upper() + question[1:] + "?"):
        print("Cancelled. Nothing was committed, pushed or posted.")
        return

    if need_commit:
        run(["git", "add", "-A"], worktree)
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
            f.write(texts["commit_message"] + "\n")
            message_file = f.name
        try:
            print("\n$ git commit  (your hooks run now)")
            result = subprocess.run(["git", "commit", "-F", message_file], cwd=worktree, check=False)
        finally:
            os.unlink(message_file)
        if result.returncode != 0:
            raise PublishError(
                "git commit failed (see the hook output above). Your changes are staged; "
                "fix the problem, then run publish again. Nothing was pushed."
            )

    commits_text = pushed_commits(worktree, branch)  # before the push moves origin/<branch>
    if need_push:
        print(f"\n$ git push -u origin {branch}  (your pre-push hook runs now)")
        if subprocess.run(["git", "push", "-u", "origin", branch], cwd=worktree, check=False).returncode != 0:
            raise PublishError(
                "git push failed (see above). If the branch has new commits on GitHub, "
                f"run `git pull` in {worktree}, then publish again."
            )

    if need_pr:
        with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as f:
            f.write(texts["pr_body"] + "\n")
            body_file = f.name
        command = ["gh", "pr", "create", "--draft", "--repo", repo, "--head", branch,
                   "--title", texts["pr_title"], "--body-file", body_file]
        if base:
            command += ["--base", base]
        try:
            url = run(command, worktree)
        finally:
            os.unlink(body_file)
        print(f"\nDraft PR created: {url}")
    else:
        print(f"\nPushed. The PR is updated: {pr['url']}" if need_push else f"\nPR: {pr['url']}")

    if post_comment:
        from pr_review import UPDATE_COMMENT_MARKER

        body = texts["comment"].replace(COMMITS_TOKEN, commits_text) + "\n\n" + UPDATE_COMMENT_MARKER
        with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as f:
            f.write(body + "\n")
            comment_file = f.name
        try:
            url = run(["gh", "pr", "comment", str(pr["number"]), "--repo", repo,
                       "--body-file", comment_file], worktree)
        except PublishError as error:
            raise PublishError(f"The push succeeded, but posting the PR comment failed: {error}") from error
        finally:
            os.unlink(comment_file)
        print(f"Comment posted: {url}")
    if rounds and (post_comment or want_comment):
        # Reported (or deliberately skipped by emptying the section): don't offer it again.
        mark_announced(paths.task_dir, repository, [r["round"] for r in rounds])


def publish(task: str, *, only: str | None, manual: bool, base: str | None,
            comment: bool = True) -> None:
    for tool in ("git", "gh") + (() if manual else ("claude",)):
        if shutil.which(tool) is None:
            raise PublishError(f"'{tool}' is not on PATH.")

    unfinished = unfinished_runs(task)
    if unfinished:
        raise PublishError(
            f"An unfinished {unfinished[-1]} exists for this task. Finish it "
            "(orchestrator.py --resume) or discard it (--fresh) before publishing."
        )

    paths = task_paths(task)
    repositories = [only] if only else list(REPOSITORIES)
    summary, outcome = latest_summary(paths.task_dir)
    results_path, results = latest_test_results(paths.task_dir)

    tested_at = results_path.stat().st_mtime if results_path else 0.0
    changed_since = max(newest_change(paths.worktree(r)) for r in repositories) > tested_at
    if results is None or changed_since:
        reason = "No test results found" if results is None else \
            "Your changes are newer than the last test run"
        print(f"\n{reason}: the PR's Testing section would not describe this code.")
        if input("Run all checks now? (recommended) [Y/n]: ").strip().lower() in {"", "y", "yes"}:
            from orchestrator import last_run_number
            from test_runner import run_checks

            number = last_run_number(task) + 1
            print(f"Running checks (tasks/{task}/runs/run-{number})…")
            results = run_checks(task, number)
            results_path = paths.run_dir(number) / "test-results.json"
            print(f"Checks: {'PASS' if results['passed'] else 'FAIL'}")
            if not results["passed"] and not ask("Some checks failed. Publish anyway?"):
                print(f"Cancelled. See {paths.run_dir(number) / 'test-results.md'}")
                return
        else:
            print("OK. The Testing section will say which run the results come from.")
    elif outcome != "PASSED":
        print(f"\nWARNING: the latest review did not pass ({outcome or 'no summary found'}).")
        if summary:
            print(f"See {summary}")
        if not ask("Publish anyway?"):
            print("Cancelled.")
            return

    for repository in repositories:
        publish_repository(task, repository, manual=manual, base=base,
                           results_path=results_path, results=results, comment=comment)
