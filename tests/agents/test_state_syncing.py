"""Tests for the state-sync agent."""

from pathlib import Path

from robotsix_mill.agents import state_syncing as state_sync_agent
from robotsix_mill.config import Settings
from robotsix_mill.core import db


def _make_settings(tmp_path, **overrides):
    """Create Settings with data_dir pointing to tmp_path."""
    overrides.setdefault("data_dir", str(tmp_path / "data"))
    s = Settings(**overrides)
    db.reset_engine()
    db.init_db(s, board_id="test-board")
    return s


# --- Agent tests ---


def test_state_sync_system_prompt_covers_key_dimensions():
    """The state-sync agent prompt must cover key inspection dimensions."""
    p = state_sync_agent.SYSTEM_PROMPT.lower()
    for kw in (
        "states.py",
        "state",
        "enum",
        "stale",
        "typo",
        "memory",
    ):
        assert kw in p, f"state-sync prompt missing dimension cue: {kw}"
    # Must use explore/read_file/list_dir tools.
    assert "explore" in p
    assert "read_file" in p
    assert "list_dir" in p


def test_state_sync_result_model():
    """StateSyncResult has the expected fields and defaults."""
    result = state_sync_agent.StateSyncResult(
        updated_memory="memory",
        draft_titles=["title1"],
        draft_bodies=["body1"],
        gap_ids=["gap1"],
    )
    assert result.updated_memory == "memory"
    assert len(result.draft_titles) == 1
    assert len(result.draft_bodies) == 1
    assert len(result.gap_ids) == 1

    # Defaults
    default_result = state_sync_agent.StateSyncResult()
    assert default_result.updated_memory == ""
    assert default_result.draft_titles == []
    assert default_result.draft_bodies == []
    assert default_result.gap_ids == []


def test_state_sync_result_field_types():
    """StateSyncResult fields have correct types."""
    result = state_sync_agent.StateSyncResult(
        updated_memory="# State-Sync Memory\n",
        draft_titles=["state sync: stale — old_value"],
        draft_bodies=["Found stale reference in..."],
        gap_ids=["stale_old_value"],
    )
    assert isinstance(result.updated_memory, str)
    assert isinstance(result.draft_titles, list)
    assert isinstance(result.draft_bodies, list)
    assert isinstance(result.gap_ids, list)
    assert all(isinstance(t, str) for t in result.draft_titles)
    assert all(isinstance(b, str) for b in result.draft_bodies)
    assert all(isinstance(g, str) for g in result.gap_ids)


# --- Config tests ---


def test_state_sync_config_defaults():
    """State-sync config has correct defaults."""
    s = Settings()
    assert s.state_sync_interval_seconds == 604800


def test_state_sync_interval_config():
    """State-sync interval can be overridden (0 disables)."""
    s = Settings(state_sync_interval_seconds="43200")
    assert s.state_sync_interval_seconds == 43200

    s2 = Settings(state_sync_interval_seconds="0")
    assert s2.state_sync_interval_seconds == 0


# --- SourceKind tests ---


def test_sourcekind_has_state_sync():
    """SourceKind enum includes STATE_SYNC."""
    from robotsix_mill.core.models import SourceKind

    assert hasattr(SourceKind, "STATE_SYNC")
    assert SourceKind.STATE_SYNC == "state_sync"


def test_state_sync_in_periodic_pass_configs():
    """The state_sync entry exists in PERIODIC_PASS_CONFIGS."""
    from robotsix_mill.agents.runners.periodic_runner import PERIODIC_PASS_CONFIGS

    assert "state_sync" in PERIODIC_PASS_CONFIGS
    cfg = PERIODIC_PASS_CONFIGS["state_sync"]
    assert cfg.label == "state_sync"
    assert cfg.agent_module_attr == "state_syncing"
    assert cfg.agent_fn_name == "run_state_sync_agent"
    assert cfg.requires_repo is True


def test_state_sync_in_builtin_kinds():
    """state_sync is listed in _BUILTIN_KINDS as mill_only."""
    from robotsix_mill.agents.periodic_loader import _BUILTIN_KINDS

    assert "state_sync" in _BUILTIN_KINDS
    assert _BUILTIN_KINDS["state_sync"] == "mill_only"


# --- Workflow portability gate (meta runner) ---


def test_is_internal_workflow_proposal_detects_state_sync():
    """_is_internal_workflow_proposal catches state_sync on a non-mill repo."""
    from robotsix_mill.meta.runner import _is_internal_workflow_proposal

    title = "Enable state_sync periodic workflow on cf82"
    body = (
        "Add a `.robotsix-mill/periodic/state_sync.yaml` presence file "
        "to enable state syncing on the cf82 repo."
    )
    result = _is_internal_workflow_proposal(title, body, "cf82")
    assert result == "state_sync"


def test_is_internal_workflow_proposal_allows_mill_repo():
    """Internal workflows ARE valid for robotsix-mill itself."""
    from robotsix_mill.meta.runner import _is_internal_workflow_proposal

    title = "Enable state_sync periodic workflow on mill"
    body = (
        "Add a `.robotsix-mill/periodic/state_sync.yaml` presence file "
        "to enable state syncing."
    )
    result = _is_internal_workflow_proposal(title, body, "robotsix-mill")
    assert result is None


def test_is_internal_workflow_proposal_allows_portable():
    """Portable workflows are allowed on any repo."""
    from robotsix_mill.meta.runner import _is_internal_workflow_proposal

    title = "Enable audit periodic workflow on cf82"
    body = (
        "Add a `.robotsix-mill/periodic/audit.yaml` presence file "
        "to enable auditing on the cf82 repo."
    )
    result = _is_internal_workflow_proposal(title, body, "cf82")
    assert result is None


def test_is_internal_workflow_proposal_no_match_returns_none():
    """Drafts without presence-file patterns return None."""
    from robotsix_mill.meta.runner import _is_internal_workflow_proposal

    result = _is_internal_workflow_proposal(
        "Add a new lint rule", "Update pyproject.toml", "cf82"
    )
    assert result is None


def test_is_internal_workflow_proposal_detects_frontend_sync():
    """frontend_sync (mill_only) is caught on non-mill repos."""
    from robotsix_mill.meta.runner import _is_internal_workflow_proposal

    body = "Create `.robotsix-mill/periodic/frontend_sync.yaml` on 7efb"
    result = _is_internal_workflow_proposal("", body, "7efb")
    assert result == "frontend_sync"


def test_state_sync_presence_file(tmp_path):
    """The per-repo presence file at .robotsix-mill/periodic/state_sync.yaml
    is well-formed."""
    import yaml

    repo_root = Path(__file__).parent.parent.parent
    presence = repo_root / ".robotsix-mill" / "periodic" / "state_sync.yaml"
    assert presence.exists(), f"Missing presence file: {presence}"
    data = yaml.safe_load(presence.read_text())
    assert data["name"] == "state_sync"


# --- Deterministic mechanical-rename consolidation ---


def test_find_stale_rename_refs_consolidates_two_files_into_one_gap(tmp_path):
    """Two files referencing the same stale literal produce ONE consolidated
    gap keyed on the class (the removed state literal)."""
    repo = tmp_path / "repo"
    (repo / "tests" / "runners").mkdir(parents=True)
    (repo / "tests" / "runners" / "a_test.py").write_text(
        "def test_prune_covers_human_approval_waits():\n    pass\n"
    )
    (repo / "tests" / "runners" / "b_test.py").write_text(
        "def test_close_human_approval_state():\n    pass\n"
    )
    gaps = state_sync_agent.run_deterministic_rename_remediation(
        repo, {"human_approval": "human_issue_approval"}
    )
    assert len(gaps) == 1
    gap = gaps[0]
    assert gap.literal == "human_approval"
    assert gap.gap_id == "stale_human_approval"  # keyed on class, not file
    assert gap.title == 'state sync: stale — "human_approval"'
    assert len(gap.occurrences) == 2
    paths = {r.path for r in gap.occurrences}
    assert paths == {
        "tests/runners/a_test.py",
        "tests/runners/b_test.py",
    }
    assert "human_issue_approval" in gap.body
    assert "tests/runners/a_test.py" in gap.body
    assert "tests/runners/b_test.py" in gap.body


def test_find_stale_rename_refs_skips_legitimate_module_references(tmp_path):
    """Real module/class references sharing a removed state value's spelling
    are never flagged as stale."""
    repo = tmp_path / "repo"
    module = repo / "src" / "robotsix_mill" / "stages" / "merge"
    module.mkdir(parents=True)
    (module / "human_approval.py").write_text("class HumanApprovalMixin:\n    pass\n")
    runners = repo / "tests" / "runners"
    runners.mkdir(parents=True)
    (runners / "x_test.py").write_text(
        "def test_renamed_human_approval_ref():\n    pass\n"
    )
    gaps = state_sync_agent.run_deterministic_rename_remediation(
        repo, {"human_approval": "human_issue_approval"}
    )
    assert len(gaps) == 1
    paths = [r.path for r in gaps[0].occurrences]
    assert paths == ["tests/runners/x_test.py"]


def test_find_stale_rename_refs_separates_distinct_literals(tmp_path):
    """Distinct stale literals yield separate consolidated gaps."""
    repo = tmp_path / "repo"
    (repo / "tests").mkdir(parents=True)
    (repo / "tests" / "a_test.py").write_text("def f_human_approval():\n    pass\n")
    (repo / "tests" / "b_test.py").write_text("def f_old_draft():\n    pass\n")
    gaps = state_sync_agent.run_deterministic_rename_remediation(
        repo, {"human_approval": "human_issue_approval", "old_draft": "draft"}
    )
    assert {g.literal for g in gaps} == {"human_approval", "old_draft"}
    assert {g.gap_id for g in gaps} == {"stale_human_approval", "stale_old_draft"}


def test_remediate_consolidates_per_file_drafts_to_one_class_gap(tmp_path):
    """The deterministic post-process merges the agent's per-file stale drafts
    for the same class into a single consolidated draft."""
    repo = tmp_path / "repo"
    (repo / "tests" / "runners").mkdir(parents=True)
    (repo / "tests" / "runners" / "a_test.py").write_text(
        "def f_human_approval():\n    pass\n"
    )
    (repo / "tests" / "runners" / "b_test.py").write_text(
        "def g_human_approval():\n    pass\n"
    )
    result = state_sync_agent.StateSyncResult(
        updated_memory="memory",
        summary="scanned the tree",
        draft_titles=['state sync: stale — "human_approval"'] * 2,
        draft_bodies=["a fix for a_test.py", "b fix for b_test.py"],
        gap_ids=["stale_human_approval_in_a_test", "stale_human_approval_in_b_test"],
    )
    out = state_sync_agent._remediate_stale_rename_drafts(result, repo)
    assert len(out.draft_titles) == 1
    assert out.gap_ids == ["stale_human_approval"]
    assert "tests/runners/a_test.py" in out.draft_bodies[0]
    assert "tests/runners/b_test.py" in out.draft_bodies[0]


def test_remediate_preserves_non_stale_drafts(tmp_path):
    """Non-stale drafts pass through the deterministic post-process untouched."""
    repo = tmp_path / "repo"
    (repo / "tests").mkdir(parents=True)
    (repo / "tests" / "a_test.py").write_text("def f_human_approval():\n    pass\n")
    result = state_sync_agent.StateSyncResult(
        updated_memory="memory",
        summary="s",
        draft_titles=['state sync: typo — "readi"'],
        draft_bodies=["a typo"],
        gap_ids=["typo_readi"],
    )
    out = state_sync_agent._remediate_stale_rename_drafts(result, repo)
    assert out.draft_titles == ['state sync: typo — "readi"']
    assert out.gap_ids == ["typo_readi"]
    assert out.draft_bodies == ["a typo"]


def test_remediate_noop_without_repo_or_stale_literals():
    """No repo_dir or no stale drafts leaves the result unchanged."""
    result = state_sync_agent.StateSyncResult(
        updated_memory="memory",
        summary="s",
        draft_titles=['state sync: stale — "human_approval"'],
        draft_bodies=["fix"],
        gap_ids=["stale_human_approval_in_a"],
    )
    assert state_sync_agent._remediate_stale_rename_drafts(result, None) is result
    empty = state_sync_agent.StateSyncResult(
        updated_memory="memory",
        summary="s",
        draft_titles=['state sync: typo — "readi"'],
        draft_bodies=["fix"],
        gap_ids=["typo_readi"],
    )
    repo = None
    out = state_sync_agent._remediate_stale_rename_drafts(empty, repo)
    assert out.gap_ids == ["typo_readi"]
