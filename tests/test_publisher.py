import pytest

import publisher  # not `from publisher import tests_line`: pytest would collect it as a test
from publisher import SENSITIVE, strip_attribution


@pytest.mark.parametrize("path", [
    ".env", "backend/.env", ".env.local", "config/.env.production",
    "server.key", "certs/site.pem", "db.sqlite3", "data/app.db",
    "id_rsa", "id_ed25519.pub", "gcp-credentials.json", "secrets.yaml", "secret.env",
])
def test_sensitive_files_are_detected(path):
    assert SENSITIVE.search(path)


@pytest.mark.parametrize("path", [
    ".env.example", "backend/.env.example", "README.md", "app/keys.py", "environment.ts", "docs/secrets-guide.md",
])
def test_ordinary_files_are_not_sensitive(path):
    assert not SENSITIVE.search(path)


def test_strip_attribution_removes_ai_trailers_only():
    text = "feat: add x\n\nBody line\n\nCo-Authored-By: Claude <noreply@anthropic.com>\n🤖 Generated with [Claude Code]"
    assert strip_attribution(text) == "feat: add x\n\nBody line"
    assert strip_attribution("Co-Authored-By: Ana <ana@example.com>") == "Co-Authored-By: Ana <ana@example.com>"


def test_tests_line_summary():
    passing = {"run": 3, "finished_at": "2026-12-16T10:20:30", "checks": [{"name": "a", "passed": True}]}
    assert "all 1 checks pass" in publisher.tests_line(passing)
    failing = {**passing, "checks": [{"name": "a", "passed": True}, {"name": "e2e", "passed": False}]}
    assert "1 of 2 checks pass; not passing: e2e" in publisher.tests_line(failing)
    assert "no automated results" in publisher.tests_line(None)
