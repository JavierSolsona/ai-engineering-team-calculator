"""Pull-request review rounds: find the task's PRs, check them, fetch feedback.

The orchestrator (never an agent) talks to GitHub, read-only, through your
logged-in `gh` CLI. Agents receive the comments as text and never get GitHub
access. Nothing is ever posted to GitHub.

What is fetched per PR (bots, and the update comments `main.py publish` posts
for you, are ignored):
- unresolved review threads (file/line comments, with all replies),
- review summaries with a body (COMMENTED / CHANGES_REQUESTED),
- conversation comments on the PR.

tasks/<task>/review-history.json remembers feedback already handled in an
earlier round, so it is not sent again unless someone adds a new reply.
tasks/<task>/review-followups.json holds problems a round found in a repository
that was locked in that round; they are included in that repository's next round.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from git_utils import git_ok
from team_config import TaskPaths

# Hidden marker in the update comment `main.py publish` posts as you. Without it,
# the next review round would read your own update comment as reviewer feedback.
UPDATE_COMMENT_MARKER = "<!-- ai-engineering-team-calculator: update comment -->"

PR_URL = re.compile(r"https://github\.com/([^/]+)/([^/]+)/pull/(\d+)")
REMOTE = re.compile(r"github\.com[:/]([^/]+)/(.+?)(?:\.git)?/?$")

QUERY = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      url state headRefName headRefOid
      reviewThreads(first: 100) {
        nodes {
          isResolved isOutdated path line originalLine
          comments(first: 50) { nodes { author { login __typename } body url createdAt } }
        }
      }
      reviews(first: 50) { nodes { state body url submittedAt author { login __typename } } }
      comments(first: 100) { nodes { body url createdAt author { login __typename } } }
    }
  }
}
"""


class ReviewError(RuntimeError):
    pass


def _run(command: list[str], cwd: Path | None = None) -> str:
    result = subprocess.run(command, cwd=cwd, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise ReviewError(f"Command failed: {' '.join(command[:4])} ...\n{result.stderr.strip()}")
    return result.stdout


# ---------------------------------------------------------------------------
# Finding and checking the PR
# ---------------------------------------------------------------------------


def github_repo(worktree: Path) -> tuple[str, str]:
    url = _run(["git", "remote", "get-url", "origin"], worktree).strip()
    match = REMOTE.search(url)
    if not match:
        raise ReviewError(f"The origin remote of {worktree} is not a GitHub repository.")
    return match.group(1), match.group(2)


def find_pr(paths: TaskPaths, repository: str, url: str | None = None) -> dict:
    """Locate the open PR for this task's branch (or check the given URL)."""
    worktree = paths.worktree(repository)
    owner, name = github_repo(worktree)
    branch = paths.manifest["repositories"][repository]["branch"]

    if url:
        match = PR_URL.match(url.strip())
        if not match:
            raise ReviewError(f"Not a GitHub pull request URL: {url}")
        if (match.group(1).lower(), match.group(2).lower()) != (owner.lower(), name.lower()):
            raise ReviewError(
                f"{url} belongs to {match.group(1)}/{match.group(2)}, but the {repository} "
                f"worktree's repository is {owner}/{name}."
            )
        number = int(match.group(3))
    else:
        found = json.loads(_run([
            "gh", "pr", "list", "--repo", f"{owner}/{name}", "--head", branch,
            "--state", "open", "--json", "number",
        ]))
        if not found:
            raise ReviewError(
                f"No open pull request found for branch {branch} in {owner}/{name}. "
                f"Push the branch and open the PR, or pass --{repository}-pr URL."
            )
        number = found[0]["number"]

    pr = fetch_pr(owner, name, number)
    if pr["headRefName"] != branch:
        raise ReviewError(
            f"{pr['url']} is for branch {pr['headRefName']}, but this task's {repository} "
            f"branch is {branch}."
        )
    if pr["state"] != "OPEN":
        raise ReviewError(f"{pr['url']} is {pr['state'].lower()}, not open.")
    return {"repository": repository, "owner": owner, "name": name, "number": number, **pr}


def fetch_pr(owner: str, name: str, number: int) -> dict:
    data = json.loads(_run([
        "gh", "api", "graphql", "-f", f"query={QUERY}",
        "-F", f"owner={owner}", "-F", f"name={name}", "-F", f"number={number}",
    ]))
    pr = data["data"]["repository"]["pullRequest"]
    if pr is None:
        raise ReviewError(f"Pull request {owner}/{name}#{number} not found.")
    return pr


def check_worktree_matches(worktree: Path, pr: dict) -> None:
    """The agents must fix exactly the code the reviewers saw."""
    if _run(["git", "status", "--porcelain"], worktree).strip():
        raise ReviewError(
            f"{worktree} has uncommitted changes. Commit and push them (so reviewers see "
            "them) or stash them, then start the review round."
        )
    head = _run(["git", "rev-parse", "HEAD"], worktree).strip()
    if head == pr["headRefOid"]:
        return
    pr_head_known = git_ok(["cat-file", "-e", f"{pr['headRefOid']}^{{commit}}"], worktree)
    if pr_head_known and git_ok(["merge-base", "--is-ancestor", pr["headRefOid"], head], worktree):
        raise ReviewError(
            f"{worktree} has commits that are not pushed to {pr['url']}. "
            f"Push them first (cd {worktree} && git push), so the review and the fix "
            "refer to the same code."
        )
    raise ReviewError(
        f"{pr['url']} has commits that are not in {worktree} (for example a reviewer's "
        f"suggestion). Update the worktree first: cd {worktree} && git pull"
    )


# ---------------------------------------------------------------------------
# Feedback items
# ---------------------------------------------------------------------------


def _human(author: dict | None) -> bool:
    return bool(author) and author.get("__typename") != "Bot"


def _who(author: dict | None) -> str:
    return (author or {}).get("login") or "ghost"


def feedback_items(pr: dict) -> list[dict]:
    """Normalize unresolved threads, review summaries and conversation comments."""
    items = []
    for thread in pr["reviewThreads"]["nodes"]:
        comments = [c for c in thread["comments"]["nodes"] if _human(c["author"])]
        if thread["isResolved"] or not comments:
            continue
        line = thread["line"] or thread["originalLine"]
        location = f"{thread['path']}:{line}" if line else thread["path"]
        items.append({
            "kind": "thread",
            "key": comments[0]["url"],
            "url": comments[0]["url"],
            "location": location + (" (outdated: the code moved since)" if thread["isOutdated"] else ""),
            "text": "\n\n".join(f"@{_who(c['author'])}: {c['body'].strip()}" for c in comments),
            "last_at": max(c["createdAt"] for c in comments),
        })
    for review in pr["reviews"]["nodes"]:
        if review["state"] in {"COMMENTED", "CHANGES_REQUESTED"} and review["body"].strip() \
                and _human(review["author"]):
            items.append({
                "kind": "review",
                "key": review["url"],
                "url": review["url"],
                "location": f"review summary ({review['state'].lower().replace('_', ' ')})",
                "text": f"@{_who(review['author'])}: {review['body'].strip()}",
                "last_at": review["submittedAt"],
            })
    for comment in pr["comments"]["nodes"]:
        if comment["body"].strip() and _human(comment["author"]) \
                and UPDATE_COMMENT_MARKER not in comment["body"]:
            items.append({
                "kind": "comment",
                "key": comment["url"],
                "url": comment["url"],
                "location": "PR conversation",
                "text": f"@{_who(comment['author'])}: {comment['body'].strip()}",
                "last_at": comment["createdAt"],
            })
    return items


def to_issue(item: dict, repository: str, index: int) -> dict:
    first_line = item["text"].split(":", 1)[-1].strip().splitlines()[0] if item["text"] else ""
    return {
        "id": f"R-{repository[0].upper()}{index}",
        "repository": repository,
        "severity": "major",
        "title": first_line[:100] or "Review comment",
        "evidence": f"Where: {item['location']}\nLink: {item['url']}\n\n{item['text']}",
        "recommended_fix": "Address this review comment (see the CODE REVIEW FEEDBACK rules).",
        "source": "review",
        "key": item["key"],
        "last_at": item["last_at"],
        "url": item["url"],
    }


# ---------------------------------------------------------------------------
# History and follow-ups (small JSON files in the task folder)
# ---------------------------------------------------------------------------


def _load(path: Path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default


def _save(path: Path, data) -> None:
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def history_path(paths: TaskPaths) -> Path:
    return paths.task_dir / "review-history.json"


def followups_path(paths: TaskPaths) -> Path:
    return paths.task_dir / "review-followups.json"


def not_yet_handled(paths: TaskPaths, items: list[dict]) -> list[dict]:
    history = _load(history_path(paths), {})
    return [i for i in items if i["key"] not in history or i["last_at"] > history[i["key"]]]


def mark_handled(paths: TaskPaths, issues: list[dict]) -> None:
    history = _load(history_path(paths), {})
    for issue in issues:
        history[issue["key"]] = issue["last_at"]
    _save(history_path(paths), history)


def load_followups(paths: TaskPaths, repository: str) -> list[dict]:
    return _load(followups_path(paths), {}).get(repository, [])


def add_followups(paths: TaskPaths, repository: str, followups: list[dict]) -> None:
    """Append new follow-ups, skipping ones already pending.

    IDs (QA-1, CR-1, TEST-x) restart in every report, so the same id from another
    round can be a different problem: only the same id *and* title counts as known.
    """
    existing = load_followups(paths, repository)
    known = {(f["id"], f.get("title")) for f in existing}
    set_followups(paths, repository,
                  existing + [f for f in followups if (f["id"], f.get("title")) not in known])


def set_followups(paths: TaskPaths, repository: str, issues: list[dict]) -> None:
    data = _load(followups_path(paths), {})
    if issues:
        data[repository] = issues
    else:
        data.pop(repository, None)
    _save(followups_path(paths), data)
