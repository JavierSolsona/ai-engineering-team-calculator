"""Regression tests for the issues found in the review of PR #1."""

import subprocess
import sys

import pytest
from conftest import git

import agent_runner
import application_runner
import pr_review
import qa_report
from git_utils import tracked_changes, untracked_files
from team_config import TaskPaths

# --- Your own update comment is not reviewer feedback ------------------------


def pr_with_comments(*bodies):
    author = {"login": "me", "__typename": "User"}
    return {
        "reviewThreads": {"nodes": []},
        "reviews": {"nodes": []},
        "comments": {"nodes": [
            {"body": body, "url": f"https://x/{i}", "createdAt": "2026-01-01T00:00:00Z", "author": author}
            for i, body in enumerate(bodies)
        ]},
    }


def test_update_comment_posted_by_publish_is_ignored():
    pr = pr_with_comments(f"Pushed:\n- abc fix\n\n{pr_review.UPDATE_COMMENT_MARKER}", "Please rename this")
    assert [i["text"] for i in pr_review.feedback_items(pr)] == ["@me: Please rename this"]


def test_comments_by_the_pr_author_still_count():  # self-review on a solo project
    assert len(pr_review.feedback_items(pr_with_comments("Missing test for the error case"))) == 1


# --- Rework only goes to an in-scope repository with something to fix --------


def test_rework_target_is_backend_first():
    issues = {"backend": [{"id": "1"}], "frontend": [{"id": "2"}]}
    assert qa_report.rework_target(issues, ["backend", "frontend"]) == "backend"
    assert qa_report.rework_target({"backend": [], "frontend": [{"id": "2"}]}, ["backend", "frontend"]) == "frontend"


def test_rework_target_none_when_nothing_to_fix():
    # e.g. QA verdict "fail" with only minor issues
    assert qa_report.rework_target({"backend": [], "frontend": []}, ["backend", "frontend"]) is None


def test_rework_target_never_leaves_the_scope():
    assert qa_report.rework_target({"backend": [], "frontend": [{"id": "2"}]}, ["backend"]) is None


# --- Follow-ups with a reused id are kept ------------------------------------


def test_follow_up_with_a_reused_id_but_new_problem_is_kept(tmp_path):
    paths = TaskPaths("t", tmp_path, tmp_path, {})
    pr_review.add_followups(paths, "backend", [{"id": "QA-1", "title": "Missing 404 on delete"}])
    pr_review.add_followups(paths, "backend", [
        {"id": "QA-1", "title": "Missing 404 on delete"},       # same problem again: skipped
        {"id": "QA-1", "title": "Total is rounded wrongly"},    # same id, different problem: kept
    ])
    titles = [f["title"] for f in pr_review.load_followups(paths, "backend")]
    assert titles == ["Missing 404 on delete", "Total is rounded wrongly"]


# --- An app that crashes during the checks is the developer's problem --------


def test_crashed_app_names_its_repository(tmp_path):
    process = subprocess.Popen([sys.executable, "-c", "raise SystemExit(3)"])
    process.wait()
    spec = application_runner.AppSpec(name="backend", worktree=tmp_path, command=[], health_url="http://x",
                                      env={}, setup=[], database_check=None)
    runner = object.__new__(application_runner.ApplicationRunner)
    runner.running = [application_runner.RunningApp(spec, process, tmp_path / "backend.log")]

    with pytest.raises(application_runner.ApplicationError) as error:
        runner.assert_alive()
    assert error.value.repository == "backend"

    decision = qa_report.decide(
        {"passed": False, "startup_error": {"repository": error.value.repository, "message": str(error.value)},
         "checks": []},
        {"verdict": "pass", "summary": "s", "issues": []},
    )
    assert decision["environment_issues"] == []
    assert qa_report.rework_target(decision["issues"], ["backend", "frontend"]) == "backend"


# --- A status file that is JSON but not an object ----------------------------


@pytest.mark.parametrize("content", ['["done"]', '"done"', "42", "null", "not json"])
def test_unusable_status_file_counts_as_missing(tmp_path, content):
    path = tmp_path / "status.json"
    path.write_text(content, encoding="utf-8")
    assert agent_runner.read_status(path) is None


def test_status_file_object_is_returned(tmp_path):
    path = tmp_path / "status.json"
    path.write_text('{"status": "done", "summary": "ok"}', encoding="utf-8")
    assert agent_runner.read_status(path) == {"status": "done", "summary": "ok"}
    assert agent_runner.read_status(tmp_path / "missing.json") is None


# --- File names with non-ASCII or special characters ------------------------


def test_untracked_files_returns_real_names(repo):
    (repo / "español.ts").write_text("x", encoding="utf-8")
    (repo / "with space.txt").write_text("x", encoding="utf-8")
    assert sorted(untracked_files(repo)) == ["español.ts", "with space.txt"]
    assert all((repo / name).is_file() for name in untracked_files(repo))


def test_tracked_changes_keeps_the_name_status_format(repo):
    (repo / "ñ.md").write_text("a\n", encoding="utf-8")
    git(repo, "add", "ñ.md")
    git(repo, "commit", "-q", "-m", "add")
    (repo / "README.md").write_text("changed\n", encoding="utf-8")
    git(repo, "mv", "ñ.md", "año.md")
    assert sorted(tracked_changes(repo)) == ["M\tREADME.md", "R100\tñ.md\taño.md"]


def test_code_review_diff_includes_non_ascii_new_files(repo, tmp_path):
    import code_review

    (repo / "español.ts").write_text("export const hola = 1\n", encoding="utf-8")
    code_review.write_diff(repo, git(repo, "rev-parse", "HEAD"), tmp_path / "d.txt")
    assert "+export const hola = 1" in (tmp_path / "d.txt").read_text(encoding="utf-8")


def test_locked_worktree_guard_sees_non_ascii_new_files(repo, tmp_path, monkeypatch):
    import orchestrator

    manifest = {"repositories": {"backend": {"worktree": str(repo), "original": str(repo)}}}
    paths = TaskPaths("t", tmp_path, tmp_path, manifest)
    monkeypatch.setattr(orchestrator, "task_paths", lambda _task: paths)

    def snapshot():
        return orchestrator.protected_snapshot({"task": "t"}, include_plan=True, locked=["backend"])

    before = snapshot()
    (repo / "ñ.txt").write_text("sneaky", encoding="utf-8")  # a locked worktree gets a new file
    assert snapshot()["backend worktree"] != before["backend worktree"]
