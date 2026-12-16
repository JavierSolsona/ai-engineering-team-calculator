import pytest
from conftest import git

import code_review


def finding(severity="major", repository="backend", line=12, id="CR-1"):
    return {"id": id, "repository": repository, "severity": severity, "file": "app/views.py",
            "line": line, "title": "t", "evidence": "e", "recommended_fix": "f"}


def test_validate_accepts_a_good_report():
    assert code_review.validate({"summary": "fine", "findings": [finding(), finding(line=None, id="CR-2")]}) == []


@pytest.mark.parametrize("line", [0, -3, True, "12"])
def test_validate_rejects_bad_line_numbers(line):
    errors = code_review.validate({"summary": "s", "findings": [finding(line=line)]})
    assert any(".line" in e for e in errors)


def test_validate_rejects_duplicate_ids():
    errors = code_review.validate({"summary": "s", "findings": [finding(), finding()]})
    assert any("used twice" in e for e in errors)


def test_blocking_issues_and_suggestions_split_by_severity():
    report = {"summary": "s", "findings": [
        finding("critical", "backend", id="CR-1"),
        finding("minor", "frontend", id="CR-2"),
    ]}
    blocking = code_review.blocking_issues(report, {"critical", "major"})
    assert [i["id"] for i in blocking["backend"]] == ["CR-1"]
    assert blocking["frontend"] == []
    assert blocking["backend"][0]["evidence"].startswith("At app/views.py:12")
    assert [f["id"] for f in code_review.suggestions(report, {"critical", "major"})] == ["CR-2"]


def test_blocking_severities_from_config_and_unknown_values():
    def config(value):
        return {"agents": {"roles": {"code_reviewer": {"blocking_severities": value}}}}

    assert code_review.blocking_severities({"agents": {}}) == {"critical", "major"}
    assert code_review.blocking_severities(config(["critical"])) == {"critical"}
    with pytest.raises(ValueError):
        code_review.blocking_severities(config(["blocker"]))


def test_write_diff_includes_committed_uncommitted_and_new_files(repo, tmp_path):
    base = git(repo, "rev-parse", "HEAD")
    (repo / "README.md").write_text("hello\nchanged\n", encoding="utf-8")
    (repo / "new.py").write_text("print('new')\n", encoding="utf-8")

    size = code_review.write_diff(repo, base, tmp_path / "out" / "diff.txt")
    diff = (tmp_path / "out" / "diff.txt").read_text(encoding="utf-8")
    assert size > 0
    assert "+changed" in diff
    assert "new file (untracked)" in diff and "+print('new')" in diff


def test_base_commit_prefers_the_recorded_commit(repo):
    assert code_review.base_commit(repo, "abc123") == "abc123"
    assert code_review.base_commit(repo, None) == git(repo, "rev-parse", "HEAD")  # no origin: HEAD
