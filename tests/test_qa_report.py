"""The pass/fail rule: real exit codes decide; QA can only make it stricter."""

from qa_report import decide, validate


def check(name, repository, passed, exit_code=None):
    return {
        "name": name, "repository": repository, "command": ["run", name], "passed": passed,
        "exit_code": (0 if passed else 1) if exit_code is None else exit_code,
        "log": f"logs/{name}.log", "log_tail": "" if passed else "boom",
    }


def results(*checks, startup_error=None):
    return {
        "passed": startup_error is None and all(c["passed"] for c in checks),
        "startup_error": startup_error,
        "checks": list(checks),
    }


def report(verdict="pass", issues=()):
    return {"verdict": verdict, "summary": "ok", "issues": list(issues)}


def issue(repository="backend", severity="major", id="QA-1"):
    return {"id": id, "repository": repository, "severity": severity, "title": "t",
            "evidence": "e", "recommended_fix": "f"}


def test_all_green_passes():
    decision = decide(results(check("lint", "frontend", True)), report())
    assert decision["passed"] is True
    assert decision["issues"] == {"backend": [], "frontend": []}


def test_qa_pass_cannot_hide_a_failed_command():
    decision = decide(results(check("backend-tests", "backend", False)), report("pass"))
    assert decision["passed"] is False
    [found] = decision["issues"]["backend"]
    assert found["id"] == "TEST-backend-tests"
    assert found["severity"] == "critical"
    assert found["source"] == "automated"


def test_qa_can_fail_green_tests():
    decision = decide(results(check("lint", "frontend", True)), report("fail", [issue("frontend")]))
    assert decision["passed"] is False
    assert [i["source"] for i in decision["issues"]["frontend"]] == ["qa"]


def test_minor_qa_issues_do_not_block():
    decision = decide(results(check("lint", "frontend", True)), report("pass", [issue(severity="minor")]))
    assert decision["passed"] is True


def test_startup_error_is_routed_to_its_repository():
    startup = {"repository": "frontend", "message": "vite did not start"}
    decision = decide(results(startup_error=startup), report())
    assert decision["passed"] is False
    assert decision["issues"]["frontend"][0]["id"] == "TEST-startup"


def test_startup_error_without_repository_is_an_environment_issue():
    decision = decide(results(startup_error={"repository": None, "message": "port busy"}), report())
    assert decision["passed"] is False
    assert decision["environment_issues"][0]["id"] == "TEST-startup"


def test_not_run_checks_are_not_duplicated_as_issues():
    not_run = check("e2e", "frontend", False, exit_code=None)
    not_run["exit_code"] = None
    decision = decide(results(not_run), report())
    assert decision["passed"] is False  # still fails: results["passed"] is False
    assert decision["issues"]["frontend"] == []


def test_validate_accepts_a_good_report():
    assert validate(report("fail", [issue()])) == []


def test_validate_rejects_pass_with_blocking_issue():
    errors = validate(report("pass", [issue(severity="critical")]))
    assert any("cannot be \"pass\"" in e for e in errors)


def test_validate_reports_bad_fields():
    bad = {"verdict": "maybe", "summary": "", "issues": [{"id": "", "repository": "db", "severity": "huge"}]}
    errors = "\n".join(validate(bad))
    for expected in ('"verdict"', '"summary"', "issues[0].id", "issues[0].repository", "issues[0].severity"):
        assert expected in errors


def test_validate_review_round_needs_every_comment_id():
    good = {**report(), "review_comments": [{"id": "R-1", "status": "fixed", "note": "done"}]}
    assert validate(good, ["R-1"]) == []
    errors = validate(good, ["R-1", "R-2"])
    assert any("R-2" in e for e in errors)
