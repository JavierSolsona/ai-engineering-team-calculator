from pathlib import Path

import team_config
from team_config import ROOT, display_path, load_config, relativize_documents, slugify


def test_slugify_makes_folder_and_branch_safe_names():
    assert slugify("Calculator History") == "calculator-history"
    assert slugify("  Add / Login!! ") == "add-login"
    assert slugify("already-a-slug") == "already-a-slug"


def test_slugify_rejects_names_without_letters_or_numbers():
    import pytest

    with pytest.raises(ValueError):
        slugify("!!!")


def test_display_path_makes_machine_paths_relative():
    text = f"{ROOT}/tasks/x/plan.md | {ROOT.parent}/backend-repo | {Path.home()}/.cache/x | /usr/bin/python"
    assert display_path(text) == "tasks/x/plan.md | ../backend-repo | ~/.cache/x | /usr/bin/python"


def test_relativize_documents_only_touches_shared_documents(tmp_path):
    (tmp_path / "implementation-plan.md").write_text(f"Work in {ROOT}/workspaces/t/backend\n", encoding="utf-8")
    (tmp_path / "api-contract.md").write_text("No paths here\n", encoding="utf-8")
    (tmp_path / "notes.log").write_text(f"{ROOT}/x\n", encoding="utf-8")

    assert relativize_documents(tmp_path) == ["implementation-plan.md"]
    assert (tmp_path / "implementation-plan.md").read_text(encoding="utf-8") == "Work in workspaces/t/backend\n"
    assert (tmp_path / "notes.log").read_text(encoding="utf-8") == f"{ROOT}/x\n"  # logs keep full paths


def test_load_config_resolves_relative_repository_paths(monkeypatch):
    monkeypatch.delenv("AI_TEAM_BACKEND_REPO", raising=False)
    path = Path(load_config()["repositories"]["backend"]["path"])
    assert path.is_absolute()
    assert path.parent == ROOT.parent  # config says "../ai-calculator-back"


def test_load_config_environment_variable_wins(monkeypatch, tmp_path):
    monkeypatch.setenv("AI_TEAM_BACKEND_REPO", str(tmp_path / "elsewhere"))
    assert load_config()["repositories"]["backend"]["path"] == str(tmp_path / "elsewhere")


def test_load_config_expands_home(monkeypatch):
    monkeypatch.setenv("AI_TEAM_FRONTEND_REPO", "~/front")
    assert load_config()["repositories"]["frontend"]["path"] == str(Path.home() / "front")


def test_shared_documents_match_gitignore_allowlist():
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    for name in team_config.SHARED_DOCUMENTS:
        assert f"!tasks/*/{name}" in gitignore
