"""What `main.py clean` plans to do (no Git commands run here)."""

from pathlib import Path

from cleanup import Plan, RepositoryState, plan_repository


def state(tmp_path: Path, **overrides) -> RepositoryState:
    values = {"repository": "backend", "original": tmp_path, "worktree": tmp_path / "wt",
              "branch": "ai/t-backend", "registered": True, "exists": True, "tip": "abc"}
    return RepositoryState(**(values | overrides))


def plan_for(st, *, force=False, keep_branches=False) -> Plan:
    plan = Plan()
    plan_repository(st, plan, force=force, keep_branches=keep_branches)
    return plan


def descriptions(plan):
    return [s.description for s in plan.steps]


def test_merged_branch_and_clean_worktree_are_removed(tmp_path):
    plan = plan_for(state(tmp_path, merged="PR #5 merged"))
    assert not plan.blockers
    assert any("remove worktree" in d for d in descriptions(plan))
    assert any("delete local branch ai/t-backend (PR #5 merged)" in d for d in descriptions(plan))


def test_uncommitted_changes_block_without_force(tmp_path):
    plan = plan_for(state(tmp_path, changes=[" M app.py"], merged="merged"))
    assert plan.blockers and "uncommitted changes" in plan.blockers[0]
    assert not any("remove worktree" in d for d in descriptions(plan))


def test_force_lists_what_is_lost(tmp_path):
    plan = plan_for(state(tmp_path, changes=[" M app.py"]), force=True)
    assert not plan.blockers
    assert any("uncommitted changes" in loss for loss in plan.losses)
    assert any("commits of branch" in loss for loss in plan.losses)  # not pushed, not merged


def test_unmerged_branch_is_kept_without_force(tmp_path):
    plan = plan_for(state(tmp_path, pushed=True))
    assert not any("delete local branch" in d for d in descriptions(plan))
    assert any("not merged" in k and "it is on origin" in k for k in plan.kept)


def test_keep_branches_and_checked_out_elsewhere(tmp_path):
    assert any("--keep-branches" in k for k in plan_for(state(tmp_path, merged="m"), keep_branches=True).kept)
    elsewhere = plan_for(state(tmp_path, merged="m", checked_out_elsewhere=tmp_path / "other"))
    assert any("checked out in" in k for k in elsewhere.kept)


def test_unknown_folder_in_place_of_a_worktree_is_a_blocker(tmp_path):
    (tmp_path / "wt").mkdir()
    (tmp_path / "wt" / "file.txt").write_text("x", encoding="utf-8")
    plan = plan_for(state(tmp_path, registered=False, tip=None))
    assert plan.blockers and "is not a worktree" in plan.blockers[0]


def test_deleted_worktree_still_registered_is_pruned(tmp_path):
    plan = plan_for(state(tmp_path, exists=False, tip=None))
    assert any("git worktree prune" in d for d in descriptions(plan))
