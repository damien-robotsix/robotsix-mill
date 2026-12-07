from robotsix_mill.config import Settings
from robotsix_mill.core import db
from robotsix_mill.core.service import TicketService
from robotsix_mill.core.states import State
from robotsix_mill.scm.forge import github
from robotsix_mill.stages import StageContext
from robotsix_mill.stages.merge import MergeStage


def _ctx(tmp_path, **env):
    db.reset_engine()
    env.setdefault("data_dir", str(tmp_path / "data"))
    repo_auto_merge_enabled = env.pop("repo_auto_merge_enabled", False)
    # Mirror forge_token into Secrets so get_secrets() works
    ft = env.pop("FORGE_TOKEN", None)
    if ft is not None:
        import robotsix_mill.config as _cfg
        from robotsix_mill.config import Secrets, _reset_secrets

        _reset_secrets()
        _cfg._secrets = Secrets(forge_token=ft)
    s = Settings(**env)
    db.init_db(s, board_id="test-board")
    from robotsix_mill.config import RepoConfig

    return StageContext(
        settings=s,
        service=TicketService(s, board_id="test-board"),
        repo_config=RepoConfig(
            repo_id="test-repo",
            board_id="test-board",
            langfuse_project_name="test",
            langfuse_public_key="pk-test",
            langfuse_secret_key="sk-test",
            auto_merge_enabled=repo_auto_merge_enabled,
        ),
    )


def _human_mr_approval(ctx):
    t = ctx.service.create("x", "y")
    for st in (
        State.READY,
        State.DELIVERABLE,
        State.IMPLEMENT_COMPLETE,
        State.HUMAN_MR_APPROVAL,
    ):
        ctx.service.transition(t.id, st)
    ctx.service.set_branch(t.id, f"mill/{t.id}")
    return ctx.service.get(t.id)


def _implement_complete(ctx):
    """Create a ticket in IMPLEMENT_COMPLETE state (PR open, gates not verified)."""
    t = ctx.service.create("x", "y")
    for st in (State.READY, State.DELIVERABLE, State.IMPLEMENT_COMPLETE):
        ctx.service.transition(t.id, st)
    ctx.service.set_branch(t.id, f"mill/{t.id}")
    return ctx.service.get(t.id)


def _in_rebasing(ctx):
    """Create a ticket already in REBASING state."""
    t = _implement_complete(ctx)
    ctx.service.transition(t.id, State.REBASING, note="PR conflicting")
    return ctx.service.get(t.id)


def _gh(tmp_path, **extra):
    # When auto_merge_enabled is set to "true", also opt in the repo.
    if (
        extra.get("auto_merge_enabled") == "true"
        and "repo_auto_merge_enabled" not in extra
    ):
        extra["repo_auto_merge_enabled"] = True
    return _ctx(
        tmp_path,
        forge_kind="github",
        FORGE_TOKEN="t",
        forge_remote_url="https://github.com/o/r.git",
        **extra,
    )


# ============================================================
# E. Auto-merge gate (new)
# ============================================================


def _write_review_artifact(
    ctx, ticket, *, verdict="APPROVE", eligible=True, comment="", head_sha=None
):
    """Helper: write a review.md artifact for auto-merge tests."""
    art_dir = ctx.service.workspace(ticket).artifacts_dir
    art_dir.mkdir(parents=True, exist_ok=True)
    text = f"verdict: {verdict}\nauto_merge_eligible: {str(eligible).lower()}\n"
    if head_sha is not None:
        text += f"head_sha: {head_sha}\n"
    if comment:
        text += f"comment: {comment}\n"
    (art_dir / "review.md").write_text(text, encoding="utf-8")


def test_auto_merge_fires_when_all_conditions_met(tmp_path, monkeypatch):
    """Mergeable + CI success + auto_merge_enabled + review_enabled +
    artifact auto_merge_eligible: true + merge_pr returns merged → DONE."""
    ctx = _gh(tmp_path, auto_merge_enabled="true", review_enabled="true")
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "open",
            "url": "https://gh/o/r/pull/1",
            "mergeable": True,
            "author": "mill-bot",
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch: {"conclusion": "success", "failing": []},
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "merge_pr",
        lambda self, *, source_branch: {"merged": True, "reason": "merged"},
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_files",
        lambda self, *, source_branch: [],
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "get_authenticated_user_login",
        lambda self: "mill-bot",
    )

    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t)

    out = MergeStage().run(t, ctx)
    assert out.next_state is State.DONE
    assert "auto-merged" in out.note


def test_auto_merge_skipped_when_flag_disabled(tmp_path, monkeypatch):
    """auto_merge_enabled=False → HUMAN_MR_APPROVAL (standard no-op)."""
    ctx = _gh(tmp_path, auto_merge_enabled="false", review_enabled="true")
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "open",
            "url": "u",
            "mergeable": True,
            "author": "mill-bot",
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch: {"conclusion": "success", "failing": []},
    )

    merge_called = []
    monkeypatch.setattr(
        github.GitHubForge,
        "merge_pr",
        lambda self, *, source_branch: merge_called.append(1) or {"merged": True},
    )

    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t)

    out = MergeStage().run(t, ctx)
    assert out.next_state is State.HUMAN_MR_APPROVAL
    assert merge_called == []


def test_auto_merge_skipped_when_review_disabled(tmp_path, monkeypatch):
    """review_enabled=False → HUMAN_MR_APPROVAL even when auto_merge_enabled=True
    and artifact says eligible."""
    ctx = _gh(tmp_path, auto_merge_enabled="true", review_enabled="false")
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "open",
            "url": "u",
            "mergeable": True,
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch: {"conclusion": "success", "failing": []},
    )

    merge_called = []
    monkeypatch.setattr(
        github.GitHubForge,
        "merge_pr",
        lambda self, *, source_branch: merge_called.append(1) or {"merged": True},
    )

    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t)

    out = MergeStage().run(t, ctx)
    assert out.next_state is State.HUMAN_MR_APPROVAL
    assert merge_called == []


def test_auto_merge_skipped_when_no_review_artifact(tmp_path, monkeypatch):
    """No review artifact — auto-merge still fires (artifact gate removed)."""
    ctx = _gh(tmp_path, auto_merge_enabled="true", review_enabled="true")
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "open",
            "url": "u",
            "mergeable": True,
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch: {"conclusion": "success", "failing": []},
    )

    merge_called = []
    monkeypatch.setattr(
        github.GitHubForge,
        "merge_pr",
        lambda self, *, source_branch: merge_called.append(1) or {"merged": True},
    )

    t = _human_mr_approval(ctx)
    # NO review artifact written

    out = MergeStage().run(t, ctx)
    assert out.next_state is State.DONE
    assert merge_called == [1]


def test_auto_merge_fires_regardless_of_artifact_verdict(tmp_path, monkeypatch):
    """Artifact auto_merge_eligible: false no longer blocks — the upstream
    human_mr_approval gate is the authoritative review decision."""
    ctx = _gh(tmp_path, auto_merge_enabled="true", review_enabled="true")
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "open",
            "url": "u",
            "mergeable": True,
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch: {"conclusion": "success", "failing": []},
    )

    merge_called = []
    monkeypatch.setattr(
        github.GitHubForge,
        "merge_pr",
        lambda self, *, source_branch: merge_called.append(1) or {"merged": True},
    )

    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t, eligible=False)

    out = MergeStage().run(t, ctx)
    assert out.next_state is State.DONE
    assert merge_called == [1]


def test_auto_merge_skipped_when_ci_pending(tmp_path, monkeypatch):
    """CI conclusion is 'pending', not 'success' → WAITING_AUTO_MERGE
    (auto-merge gate entered, waiting for CI to go green)."""
    ctx = _gh(tmp_path, auto_merge_enabled="true", review_enabled="true")
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "open",
            "url": "u",
            "mergeable": True,
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch: {"conclusion": "pending", "failing": []},
    )

    merge_called = []
    monkeypatch.setattr(
        github.GitHubForge,
        "merge_pr",
        lambda self, *, source_branch: merge_called.append(1) or {"merged": True},
    )

    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t)

    out = MergeStage().run(t, ctx)
    assert out.next_state is State.WAITING_AUTO_MERGE
    assert merge_called == []  # merge_pr not called for pending CI


def test_auto_merge_skipped_when_ci_failure(tmp_path, monkeypatch):
    """CI conclusion is 'failure' → IMPLEMENT_COMPLETE (silent fallback)."""
    ctx = _gh(tmp_path, auto_merge_enabled="true", review_enabled="true")
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "open",
            "url": "u",
            "mergeable": True,
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch: {"conclusion": "failure", "failing": []},
    )

    merge_called = []
    monkeypatch.setattr(
        github.GitHubForge,
        "merge_pr",
        lambda self, *, source_branch: merge_called.append(1) or {"merged": True},
    )

    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t)

    out = MergeStage().run(t, ctx)
    assert out.next_state is State.IMPLEMENT_COMPLETE
    assert merge_called == []


def test_auto_merge_skipped_when_not_mergeable(tmp_path, monkeypatch):
    """mergeable=False + update_branch fails → REBASING (merge_pr never called)."""
    ctx = _gh(tmp_path, auto_merge_enabled="true", review_enabled="true")
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "open",
            "url": "u",
            "mergeable": False,
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "update_branch",
        lambda self, *, source_branch: {"updated": False, "reason": "merge conflict"},
    )

    merge_called = []
    monkeypatch.setattr(
        github.GitHubForge,
        "merge_pr",
        lambda self, *, source_branch: merge_called.append(1) or {"merged": True},
    )

    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t)

    out = MergeStage().run(t, ctx)
    assert out.next_state is State.REBASING
    assert merge_called == []


def test_merge_pr_failure_blocks_on_forge_rejection(tmp_path, monkeypatch):
    """merge_pr returns {'merged': False} → BLOCKED with forge error in history."""
    ctx = _gh(tmp_path, auto_merge_enabled="true", review_enabled="true")
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "open",
            "url": "u",
            "mergeable": True,
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch: {"conclusion": "success", "failing": []},
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "merge_pr",
        lambda self, *, source_branch: {
            "merged": False,
            "reason": "branch protection",
        },
    )

    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t)

    out = MergeStage().run(t, ctx)
    assert out.next_state is State.BLOCKED


def test_auto_merge_writes_merge_artifact(tmp_path, monkeypatch):
    """On success, merge.md is written with the PR URL."""
    ctx = _gh(tmp_path, auto_merge_enabled="true", review_enabled="true")
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "open",
            "url": "https://gh/o/r/pull/42",
            "mergeable": True,
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch: {"conclusion": "success", "failing": []},
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "merge_pr",
        lambda self, *, source_branch: {"merged": True, "reason": "merged"},
    )

    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t)

    out = MergeStage().run(t, ctx)
    assert out.next_state is State.DONE
    merge_artifact = ctx.service.workspace(t).artifacts_dir / "merge.md"
    assert merge_artifact.exists()
    content = merge_artifact.read_text(encoding="utf-8")
    assert "auto-merged: https://gh/o/r/pull/42" in content


# ============================================================
# F. WAITING_AUTO_MERGE — updated for IMPLEMENT_COMPLETE fallback
# ============================================================


def test_eligible_pending_ci_goes_to_waiting_auto_merge(tmp_path, monkeypatch):
    """Eligible + CI pending → WAITING_AUTO_MERGE."""
    ctx = _gh(tmp_path, auto_merge_enabled="true", review_enabled="true")
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "open",
            "url": "u",
            "mergeable": True,
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch: {"conclusion": "pending", "failing": []},
    )
    merge_called = []
    monkeypatch.setattr(
        github.GitHubForge,
        "merge_pr",
        lambda self, *, source_branch: merge_called.append(1) or {},
    )

    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t)

    out = MergeStage().run(t, ctx)
    assert out.next_state is State.WAITING_AUTO_MERGE
    assert merge_called == []  # merge_pr never called


def test_eligible_success_auto_merges_to_done(tmp_path, monkeypatch):
    """Eligible + CI success → DONE (already covered, ensure it still passes)."""
    ctx = _gh(tmp_path, auto_merge_enabled="true", review_enabled="true")
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "open",
            "url": "u",
            "mergeable": True,
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch: {"conclusion": "success", "failing": []},
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "merge_pr",
        lambda self, *, source_branch: {"merged": True, "reason": "merged"},
    )

    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t)

    out = MergeStage().run(t, ctx)
    assert out.next_state is State.DONE


def test_eligible_forge_merge_failed_blocks_with_comment(tmp_path, monkeypatch):
    """Eligible + CI success + forge rejects → BLOCKED with forge error in history."""
    ctx = _gh(tmp_path, auto_merge_enabled="true", review_enabled="true")
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "open",
            "url": "u",
            "mergeable": True,
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch: {"conclusion": "success", "failing": []},
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "merge_pr",
        lambda self, *, source_branch: {
            "merged": False,
            "reason": "branch protection",
        },
    )

    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t)

    out = MergeStage().run(t, ctx)
    assert out.next_state is State.BLOCKED

    merge_events = [
        e for e in ctx.service.history(t.id) if (e.note or "").startswith("merge:")
    ]

    assert len(merge_events) == 1

    assert "forge merge rejected: branch protection" in (merge_events[0].note or "")


def test_not_eligible_disabled_flag_stays_human_mr_approval_with_comment(
    tmp_path, monkeypatch
):
    """auto_merge_enabled=false → HUMAN_MR_APPROVAL + comment."""
    ctx = _gh(tmp_path, auto_merge_enabled="false", review_enabled="true")
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "open",
            "url": "u",
            "mergeable": True,
            "author": "mill-bot",
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch: {"conclusion": "success", "failing": []},
    )

    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t)

    out = MergeStage().run(t, ctx)
    assert out.next_state is State.HUMAN_MR_APPROVAL

    merge_events = [
        e for e in ctx.service.history(t.id) if (e.note or "").startswith("merge:")
    ]

    assert len(merge_events) == 1

    assert "auto-merge disabled in global config" in (merge_events[0].note or "")


def test_not_eligible_review_disabled_stays_human_mr_approval_with_comment(
    tmp_path, monkeypatch
):
    """review_enabled=false → HUMAN_MR_APPROVAL + comment."""
    ctx = _gh(tmp_path, auto_merge_enabled="true", review_enabled="false")
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "open",
            "url": "u",
            "mergeable": True,
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch: {"conclusion": "success", "failing": []},
    )

    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t)

    out = MergeStage().run(t, ctx)
    assert out.next_state is State.HUMAN_MR_APPROVAL

    merge_events = [
        e for e in ctx.service.history(t.id) if (e.note or "").startswith("merge:")
    ]

    assert len(merge_events) == 1

    assert "review gate disabled" in (merge_events[0].note or "")


def test_no_review_artifact_auto_merges_when_eligible(tmp_path, monkeypatch):
    """No review artifact — auto-merge still fires (artifact check removed)."""
    ctx = _gh(tmp_path, auto_merge_enabled="true", review_enabled="true")
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "open",
            "url": "u",
            "mergeable": True,
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch: {"conclusion": "success", "failing": []},
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "merge_pr",
        lambda self, *, source_branch: {"merged": True},
    )

    t = _human_mr_approval(ctx)
    # NO review artifact

    out = MergeStage().run(t, ctx)
    assert out.next_state is State.DONE


def test_not_eligible_flagged_false_auto_merges_anyway(tmp_path, monkeypatch):
    """auto_merge_eligible: false no longer blocks — auto-merge fires."""
    ctx = _gh(tmp_path, auto_merge_enabled="true", review_enabled="true")
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "open",
            "url": "u",
            "mergeable": True,
            "author": "mill-bot",
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch: {"conclusion": "success", "failing": []},
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "merge_pr",
        lambda self, *, source_branch: {"merged": True},
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_files",
        lambda self, *, source_branch: [],
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "get_authenticated_user_login",
        lambda self: "mill-bot",
    )

    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t, eligible=False, comment="risky migration")

    out = MergeStage().run(t, ctx)
    assert out.next_state is State.DONE


def test_not_eligible_no_comment_line_auto_merges_anyway(tmp_path, monkeypatch):
    """Review artifact with eligible=False and no comment — auto-merge
    still fires (artifact check removed)."""
    ctx = _gh(tmp_path, auto_merge_enabled="true", review_enabled="true")
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "open",
            "url": "u",
            "mergeable": True,
            "author": "mill-bot",
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch: {"conclusion": "success", "failing": []},
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "merge_pr",
        lambda self, *, source_branch: {"merged": True},
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_files",
        lambda self, *, source_branch: [],
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "get_authenticated_user_login",
        lambda self: "mill-bot",
    )

    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t, eligible=False)  # no comment

    out = MergeStage().run(t, ctx)
    assert out.next_state is State.DONE


def test_comment_dedup_same_reason_no_duplicate(tmp_path, monkeypatch):
    """Two polls with the same reason → exactly 1 comment."""
    ctx = _gh(tmp_path, auto_merge_enabled="false", review_enabled="true")
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "open",
            "url": "u",
            "mergeable": True,
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch: {"conclusion": "success", "failing": []},
    )

    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t)

    # First poll → writes comment.
    MergeStage().run(t, ctx)
    merge_events_ = [
        e for e in ctx.service.history(t.id) if (e.note or "").startswith("merge:")
    ]

    assert len(merge_events_) == 1

    # Second poll — same conditions, same reason → no new comment.
    MergeStage().run(t, ctx)
    merge_events_ = [
        e for e in ctx.service.history(t.id) if (e.note or "").startswith("merge:")
    ]

    assert len(merge_events_) == 1


def test_comment_dedup_different_reason_new_comment(tmp_path, monkeypatch):
    """Reason changes → new comment fires."""
    ctx = _gh(tmp_path, auto_merge_enabled="false", review_enabled="true")
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "open",
            "url": "u",
            "mergeable": True,
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch: {"conclusion": "success", "failing": []},
    )

    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t)

    # First poll → disabled flag comment.
    MergeStage().run(t, ctx)
    merge_events_ = [
        e for e in ctx.service.history(t.id) if (e.note or "").startswith("merge:")
    ]

    assert len(merge_events_) == 1

    # Hack: change the stored reason to simulate a prior different
    # reason (e.g., was CI pending, now CI succeeded but still not
    # eligible). Then re-run — the new reason text differs.
    reason_path = ctx.service.workspace(t).artifacts_dir / "merge_reason.txt"
    reason_path.write_text("old different reason", encoding="utf-8")
    # The unchanged PR would otherwise hit the steady-state skip.
    (ctx.service.workspace(t).artifacts_dir / "human_mr_steady.json").unlink()

    MergeStage().run(t, ctx)
    merge_events_ = [
        e for e in ctx.service.history(t.id) if (e.note or "").startswith("merge:")
    ]

    assert len(merge_events_) == 2


def test_waiting_auto_merge_becomes_implement_complete_on_ci_failure(
    tmp_path, monkeypatch
):
    """WAITING_AUTO_MERGE poll where CI now fails → IMPLEMENT_COMPLETE."""
    ctx = _gh(tmp_path, auto_merge_enabled="true", review_enabled="true")
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "open",
            "url": "u",
            "mergeable": True,
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch: {"conclusion": "failure", "failing": []},
    )

    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t)
    # Transition to WAITING_AUTO_MERGE manually (simulate previous poll).
    ctx.service.transition(t.id, State.WAITING_AUTO_MERGE, note="CI pending")
    t = ctx.service.get(t.id)

    out = MergeStage().run(t, ctx)
    assert out.next_state is State.IMPLEMENT_COMPLETE


def test_waiting_auto_merge_stays_waiting_when_ci_pending(tmp_path, monkeypatch):
    """WAITING_AUTO_MERGE poll with CI still pending → stays WAITING_AUTO_MERGE
    (artifact verdict no longer affects eligibility)."""
    ctx = _gh(tmp_path, auto_merge_enabled="true", review_enabled="true")
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "open",
            "url": "u",
            "mergeable": True,
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch: {"conclusion": "pending", "failing": []},
    )

    t = _human_mr_approval(ctx)
    # Write the artifact as eligible so the WAITING_AUTO_MERGE
    # transition is plausible.
    _write_review_artifact(ctx, t, eligible=True)
    ctx.service.transition(t.id, State.WAITING_AUTO_MERGE, note="CI pending")
    t = ctx.service.get(t.id)

    # Now change the artifact to not eligible — this no longer matters.
    _write_review_artifact(ctx, t, eligible=False)

    out = MergeStage().run(t, ctx)
    assert out.next_state is State.WAITING_AUTO_MERGE


def test_waiting_auto_merge_to_done_on_ci_success(tmp_path, monkeypatch):
    """WAITING_AUTO_MERGE poll where CI is now green → DONE."""
    ctx = _gh(tmp_path, auto_merge_enabled="true", review_enabled="true")
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "open",
            "url": "u",
            "mergeable": True,
            "sha": "abc1234",
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch: {"conclusion": "success", "failing": []},
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "merge_pr",
        lambda self, *, source_branch: {"merged": True, "reason": "merged"},
    )

    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t)
    ctx.service.transition(t.id, State.WAITING_AUTO_MERGE, note="CI pending")
    t = ctx.service.get(t.id)

    out = MergeStage().run(t, ctx)
    assert out.next_state is State.DONE


# ============================================================
# WAITING_AUTO_MERGE → IMPLEMENT_COMPLETE on conflict
# ============================================================


def test_waiting_auto_merge_conflicting_falls_back_to_implement_complete(
    tmp_path, monkeypatch
):
    """WAITING_AUTO_MERGE + mergeable=False + update_branch fails → REBASING (autonomous rebase enabled by default)."""
    ctx = _gh(tmp_path, auto_merge_enabled="true", review_enabled="true")
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "open",
            "url": "u",
            "mergeable": False,
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "update_branch",
        lambda self, *, source_branch: {"updated": False, "reason": "merge conflict"},
    )

    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t)
    ctx.service.transition(t.id, State.WAITING_AUTO_MERGE, note="CI pending")
    t = ctx.service.get(t.id)

    out = MergeStage().run(t, ctx)
    assert out.next_state is State.REBASING
    assert "rebasing automatically" in out.note


def test_waiting_auto_merge_conflicting_kill_switch_falls_back_to_implement_complete(
    tmp_path, monkeypatch
):
    """WAITING_AUTO_MERGE + mergeable=False + autonomous_rebase_enabled=False → IMPLEMENT_COMPLETE."""
    ctx = _gh(
        tmp_path,
        auto_merge_enabled="true",
        review_enabled="true",
        autonomous_rebase_enabled="false",
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "open",
            "url": "u",
            "mergeable": False,
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "update_branch",
        lambda self, *, source_branch: {"updated": False, "reason": "merge conflict"},
    )

    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t)
    ctx.service.transition(t.id, State.WAITING_AUTO_MERGE, note="CI pending")
    t = ctx.service.get(t.id)

    out = MergeStage().run(t, ctx)
    assert out.next_state is State.IMPLEMENT_COMPLETE
    assert "gates no longer pass" in out.note


def test_waiting_auto_merge_conflicting_update_branch_succeeds_stays_in_waiting_auto_merge(
    tmp_path, monkeypatch
):
    """WAITING_AUTO_MERGE + mergeable=False + update_branch succeeds → WAITING_AUTO_MERGE."""
    ctx = _gh(tmp_path, auto_merge_enabled="true", review_enabled="true")
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "open",
            "url": "u",
            "mergeable": False,
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "update_branch",
        lambda self, *, source_branch: {
            "updated": True,
            "reason": "update-branch accepted",
        },
    )

    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t)
    ctx.service.transition(t.id, State.WAITING_AUTO_MERGE, note="CI pending")
    t = ctx.service.get(t.id)

    out = MergeStage().run(t, ctx)
    assert out.next_state is State.WAITING_AUTO_MERGE


def _green_behind_forge(monkeypatch, *, update_branch_result=None):
    """Patch the forge: PR open+mergeable but behind target, CI green.

    *update_branch_result* — dict return value for ``update_branch``.
    Defaults to ``{"updated": True, "reason": "update-branch accepted"}``.
    """
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "open",
            "url": "u",
            "mergeable": True,
            "mergeable_state": "behind",
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch: {
            "conclusion": "success",
            "failing": [],
            "pending": [],
        },
    )
    if update_branch_result is None:
        update_branch_result = {"updated": True, "reason": "update-branch accepted"}
    monkeypatch.setattr(
        github.GitHubForge,
        "update_branch",
        lambda self, *, source_branch: update_branch_result,
    )


def test_waiting_auto_merge_green_behind_auto_updates_and_retries(
    tmp_path, monkeypatch
):
    """WAITING_AUTO_MERGE + green CI + branch behind target →
    update-branch API called, returns WAITING_AUTO_MERGE to retry
    after CI re-runs."""
    ctx = _gh(tmp_path, auto_merge_enabled="true", review_enabled="true")
    update_calls = []
    _green_behind_forge(monkeypatch)
    # Track update_branch invocations.
    monkeypatch.setattr(
        github.GitHubForge,
        "update_branch",
        lambda self, *, source_branch: (
            update_calls.append(source_branch)
            or {"updated": True, "reason": "update-branch accepted"}
        ),
    )

    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t)
    ctx.service.transition(t.id, State.WAITING_AUTO_MERGE, note="CI pending")
    t = ctx.service.get(t.id)

    out = MergeStage().run(t, ctx)
    assert out.next_state is State.WAITING_AUTO_MERGE
    assert update_calls, "update_branch should have been called"
    assert f"mill/{t.id}" in update_calls


def test_human_mr_approval_green_behind_auto_updates_and_retries(tmp_path, monkeypatch):
    """HUMAN_MR_APPROVAL + green CI + branch behind target →
    update-branch API called, returns WAITING_AUTO_MERGE to retry
    after CI re-runs."""
    ctx = _gh(tmp_path)
    update_calls = []
    _green_behind_forge(monkeypatch)
    # Track update_branch invocations.
    monkeypatch.setattr(
        github.GitHubForge,
        "update_branch",
        lambda self, *, source_branch: (
            update_calls.append(source_branch)
            or {"updated": True, "reason": "update-branch accepted"}
        ),
    )

    t = _human_mr_approval(ctx)

    out = MergeStage().run(t, ctx)
    assert out.next_state is State.WAITING_AUTO_MERGE
    assert update_calls, "update_branch should have been called"
    assert f"mill/{t.id}" in update_calls


# Branch cleanup on DONE-via-merge (delete_branch_on_merge)
# ============================================================


def _merged_pr_status(monkeypatch):
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": True,
            "state": "closed",
            "url": "https://gh/o/r/pull/3",
        },
    )


def test_done_via_merge_deletes_branch_when_flag_enabled(tmp_path, monkeypatch):
    """delete_branch_on_merge=True → delete_branch called once with the branch."""
    ctx = _gh(tmp_path, delete_branch_on_merge=True)
    _merged_pr_status(monkeypatch)
    calls = []
    monkeypatch.setattr(
        github.GitHubForge,
        "delete_branch",
        lambda self, *, branch: calls.append(branch) or True,
    )
    t = _implement_complete(ctx)
    out = MergeStage().run(t, ctx)
    assert out.next_state is State.DONE
    assert calls == [f"mill/{t.id}"]


def test_done_via_merge_skips_delete_when_flag_disabled(tmp_path, monkeypatch):
    """delete_branch_on_merge=False → delete_branch never called."""
    ctx = _gh(tmp_path, delete_branch_on_merge=False)
    _merged_pr_status(monkeypatch)
    calls = []
    monkeypatch.setattr(
        github.GitHubForge,
        "delete_branch",
        lambda self, *, branch: calls.append(branch) or True,
    )
    t = _implement_complete(ctx)
    out = MergeStage().run(t, ctx)
    assert out.next_state is State.DONE
    assert calls == []


def test_done_via_merge_cleanup_failure_does_not_block_done(tmp_path, monkeypatch):
    """A delete_branch that raises/returns False must not prevent DONE."""
    ctx = _gh(tmp_path, delete_branch_on_merge=True)
    _merged_pr_status(monkeypatch)

    def boom(self, *, branch):
        raise RuntimeError("forge down")

    monkeypatch.setattr(github.GitHubForge, "delete_branch", boom)
    t = _implement_complete(ctx)
    out = MergeStage().run(t, ctx)
    assert out.next_state is State.DONE


def test_blocked_closed_unmerged_does_not_delete_branch(tmp_path, monkeypatch):
    """A BLOCKED/PR-closed transition must not trigger branch deletion."""
    ctx = _gh(tmp_path, delete_branch_on_merge=True)
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "closed",
            "url": "u",
        },
    )
    calls = []
    monkeypatch.setattr(
        github.GitHubForge,
        "delete_branch",
        lambda self, *, branch: calls.append(branch) or True,
    )
    t = _implement_complete(ctx)
    out = MergeStage().run(t, ctx)
    assert out.next_state is State.BLOCKED
    assert calls == []


# ============================================================


# ============================================================
# Steady-state HUMAN_MR_APPROVAL polls (GitHub quota, 2026-11-01)
# ============================================================


def _parked_green_pr(monkeypatch, pr, calls):
    """Green, not-eligible PR: pr_status returns *pr*; check_status is counted."""
    monkeypatch.setattr(
        github.GitHubForge, "pr_status", lambda self, *, source_branch: dict(pr)
    )

    def _check_status(self, *, source_branch):
        calls.append(source_branch)
        return {"conclusion": "success", "failing": []}

    monkeypatch.setattr(github.GitHubForge, "check_status", _check_status)


_OPEN_PR = {
    "merged": False,
    "state": "open",
    "url": "u",
    "mergeable": True,
    "mergeable_state": "clean",
    "sha": "a" * 40,
    "number": 7,
    "author": "mill-bot",
}


def test_parked_green_pr_skips_full_repoll_while_unchanged(tmp_path, monkeypatch):
    """A second poll of an unchanged parked PR runs only the baseline."""
    ctx = _gh(tmp_path, auto_merge_enabled="false", review_enabled="true")
    calls: list[str] = []
    _parked_green_pr(monkeypatch, _OPEN_PR, calls)
    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t)

    assert MergeStage().run(t, ctx).next_state is State.HUMAN_MR_APPROVAL
    assert MergeStage().run(t, ctx).next_state is State.HUMAN_MR_APPROVAL
    assert len(calls) == 1


def test_parked_pr_new_head_sha_forces_full_repoll(tmp_path, monkeypatch):
    """A pushed commit (new head sha) re-evaluates CI immediately."""
    ctx = _gh(tmp_path, auto_merge_enabled="false", review_enabled="true")
    calls: list[str] = []
    pr = dict(_OPEN_PR)
    _parked_green_pr(monkeypatch, pr, calls)
    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t)
    MergeStage().run(t, ctx)

    _parked_green_pr(monkeypatch, {**pr, "sha": "b" * 40}, calls)
    MergeStage().run(t, ctx)
    assert len(calls) == 2


def test_parked_pr_full_repoll_after_window(tmp_path, monkeypatch):
    """The full re-check still runs once the steady-state window expires."""
    from robotsix_mill.stages.merge import human_approval

    ctx = _gh(tmp_path, auto_merge_enabled="false", review_enabled="true")
    calls: list[str] = []
    _parked_green_pr(monkeypatch, _OPEN_PR, calls)
    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t)
    MergeStage().run(t, ctx)

    real_time = human_approval.time.time
    monkeypatch.setattr(
        human_approval.time,
        "time",
        lambda: real_time() + human_approval._STEADY_FULL_POLL_SECONDS + 1,
    )
    MergeStage().run(t, ctx)
    assert len(calls) == 2


def test_parked_pr_merged_by_human_detected_during_steady_state(tmp_path, monkeypatch):
    """Merge detection (the baseline) is never skipped."""
    ctx = _gh(tmp_path, auto_merge_enabled="false", review_enabled="true")
    calls: list[str] = []
    _parked_green_pr(monkeypatch, _OPEN_PR, calls)
    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t)
    MergeStage().run(t, ctx)

    _parked_green_pr(
        monkeypatch, {**_OPEN_PR, "merged": True, "state": "closed"}, calls
    )
    out = MergeStage().run(t, ctx)
    assert out.next_state is State.DONE
    assert len(calls) == 1


# ============================================================
# F. Content-aware sensitive-path gate (workflow diffs)
# ============================================================


def _mock_workflow_diff(monkeypatch, diff_text):
    """Route the merge gate's workflow-diff fetch to a canned diff."""
    import robotsix_mill.scm.vcs.git_ops as _git_ops_mod
    import robotsix_mill.stages.merge as _merge_mod

    monkeypatch.setattr(_git_ops_mod, "_git", lambda *args, **kwargs: str(diff_text))
    monkeypatch.setattr(
        _merge_mod, "_workspace_repo_dir", lambda ctx, ticket: "/fake/repo"
    )


def test_auto_merge_additive_workflow_change_is_eligible(tmp_path, monkeypatch):
    """A PR touching only .github/workflows/** with an additive (matrix/
    version-bump) diff auto-merges — the content-aware gate overrides the
    blanket workflow sensitive glob."""
    ctx = _gh(tmp_path, auto_merge_enabled="true", review_enabled="true")
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "open",
            "url": "u",
            "mergeable": True,
            "author": "mill-bot",
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch: {"conclusion": "success", "failing": []},
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "merge_pr",
        lambda self, *, source_branch: {"merged": True, "reason": "merged"},
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_files",
        lambda self, *, source_branch: [{"path": ".github/workflows/ci.yml"}],
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "get_authenticated_user_login",
        lambda self: "mill-bot",
    )
    _mock_workflow_diff(
        monkeypatch,
        "+python-version: ['3.10', '3.12']\n+  matrix:\n+    include: []\n",
    )

    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t)

    out = MergeStage().run(t, ctx)
    assert out.next_state is State.DONE
    assert "auto-merged" in out.note


def test_auto_merge_with_block_input_enable_auto_merges(tmp_path, monkeypatch):
    """A PR whose workflow diff only adds/removes ``with:`` inputs on an
    existing reusable call auto-merges — even when the hunk's unchanged
    context contains a ``permissions:`` line (the observed robotsix-memory
    ticket 20261121T235956Z false 'destructive workflow change')."""
    ctx = _gh(tmp_path, auto_merge_enabled="true", review_enabled="true")
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "open",
            "url": "u",
            "mergeable": True,
            "author": "mill-bot",
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch: {"conclusion": "success", "failing": []},
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "merge_pr",
        lambda self, *, source_branch: {"merged": True, "reason": "merged"},
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_files",
        lambda self, *, source_branch: [{"path": ".github/workflows/ci.yml"}],
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "get_authenticated_user_login",
        lambda self: "mill-bot",
    )
    _mock_workflow_diff(
        monkeypatch,
        "diff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml\n"
        "index 7a1f2c3..9b8d4e5 100644\n"
        "--- a/.github/workflows/ci.yml\n"
        "+++ b/.github/workflows/ci.yml\n"
        "@@ -31,7 +31,9 @@ jobs:\n"
        "  lint-workflows:\n"
        "    name: Lint workflows\n"
        "    uses: damien-robotsix/robotsix-github-workflows/.github/workflows/"
        "lint-workflows.yml@86a722f2938c1dda343bbf8d3c5989613cbf1794 # v1.5.0\n"
        "    with:\n"
        "      run-actionlint: true\n"
        "      run-zizmor: true\n"
        "+      dockerfiles: Dockerfile\n"
        "+      upload-sarif: true\n"
        "    permissions:\n"
        "      contents: read\n"
        "      security-events: write # SARIF upload from the reusable workflow\n",
    )

    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t)

    out = MergeStage().run(t, ctx)
    assert out.next_state is State.DONE
    assert "auto-merged" in out.note


def test_auto_merge_destructive_workflow_change_still_blocks(tmp_path, monkeypatch):
    """A PR touching .github/workflows/** with a destructive diff
    (permissions/token scope, deploy target) still fails closed to
    HUMAN_MR_APPROVAL."""
    ctx = _gh(tmp_path, auto_merge_enabled="true", review_enabled="true")
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "open",
            "url": "u",
            "mergeable": True,
            "author": "mill-bot",
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch: {"conclusion": "success", "failing": []},
    )
    merge_called = []
    monkeypatch.setattr(
        github.GitHubForge,
        "merge_pr",
        lambda self, *, source_branch: merge_called.append(1) or {"merged": True},
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_files",
        lambda self, *, source_branch: [{"path": ".github/workflows/deploy.yml"}],
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "get_authenticated_user_login",
        lambda self: "mill-bot",
    )
    _mock_workflow_diff(
        monkeypatch,
        "+permissions: write-all\n+  environment: production\n",
    )

    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t)

    out = MergeStage().run(t, ctx)
    assert out.next_state is State.HUMAN_MR_APPROVAL
    assert merge_called == []


def test_auto_merge_structural_additive_workflow_change_is_eligible(
    tmp_path, monkeypatch
):
    """A purely-additive workflow change (a new coverage-floor step) that
    the keyword regex cannot classify as additive still auto-merges via the
    structural workflow-YAML check."""
    ctx = _gh(tmp_path, auto_merge_enabled="true", review_enabled="true")
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "open",
            "url": "u",
            "mergeable": True,
            "author": "mill-bot",
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch: {"conclusion": "success", "failing": []},
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "merge_pr",
        lambda self, *, source_branch: {"merged": True, "reason": "merged"},
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_files",
        lambda self, *, source_branch: [{"path": ".github/workflows/ci.yml"}],
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "get_authenticated_user_login",
        lambda self: "mill-bot",
    )
    repo = tmp_path / "repo"
    wf_dir = repo / ".github" / "workflows"
    wf_dir.mkdir(parents=True)
    before = (
        "name: ci\non:\n  push:\njobs:\n"
        "  phpunit:\n    runs-on: ubuntu-latest\n"
        "    steps:\n      - run: phpunit\n"
    )
    after = (
        "name: ci\non:\n  push:\njobs:\n"
        "  phpunit:\n    runs-on: ubuntu-latest\n"
        "    steps:\n      - run: phpunit\n"
        "      - name: coverage floor\n        run: vendor/bin/phpunit --coverage-min 80\n"
    )
    (wf_dir / "ci.yml").write_text(after)
    # A unified diff whose text is *ambiguous* to the keyword regex (no
    # version/matrix/bump/SHA-pin/dependabot keywords) — only the
    # structural YAML check can approve it.
    diff_text = (
        "@@ -3,6 +3,8 @@\n jobs:\n   phpunit:\n     runs-on: ubuntu-latest\n"
        "     steps:\n       - run: phpunit\n"
        "+      - name: coverage floor\n+        run: vendor/bin/phpunit --coverage-min 80\n"
    )

    def fake_git(repo_path, *args, **kwargs):
        if args and args[0] == "diff":
            if "--name-only" in args:
                return ".github/workflows/ci.yml\0"
            return diff_text
        if args and args[0] == "show":
            return before
        return ""

    import robotsix_mill.scm.vcs.git_ops as _git_ops_mod
    import robotsix_mill.stages.merge as _merge_mod

    monkeypatch.setattr(_git_ops_mod, "_git", fake_git)
    monkeypatch.setattr(
        _merge_mod, "_workspace_repo_dir", lambda ctx, ticket: str(repo)
    )

    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t)

    out = MergeStage().run(t, ctx)
    assert out.next_state is State.DONE
    assert "auto-merged" in out.note


def test_auto_merge_removed_step_workflow_change_still_blocks(tmp_path, monkeypatch):
    """A workflow change that REMOVES an existing step (with no destructive
    keyword for the regex) still fails closed — the structural YAML check
    refuses non-additive diffs."""
    ctx = _gh(tmp_path, auto_merge_enabled="true", review_enabled="true")
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "open",
            "url": "u",
            "mergeable": True,
            "author": "mill-bot",
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch: {"conclusion": "success", "failing": []},
    )
    merge_called = []
    monkeypatch.setattr(
        github.GitHubForge,
        "merge_pr",
        lambda self, *, source_branch: merge_called.append(1) or {"merged": True},
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_files",
        lambda self, *, source_branch: [{"path": ".github/workflows/ci.yml"}],
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "get_authenticated_user_login",
        lambda self: "mill-bot",
    )
    repo = tmp_path / "repo"
    wf_dir = repo / ".github" / "workflows"
    wf_dir.mkdir(parents=True)
    before = (
        "name: ci\non:\n  push:\njobs:\n"
        "  phpunit:\n    runs-on: ubuntu-latest\n"
        "    steps:\n      - run: phpunit\n      - run: lint\n"
    )
    after = (
        "name: ci\non:\n  push:\njobs:\n"
        "  phpunit:\n    runs-on: ubuntu-latest\n"
        "    steps:\n      - run: phpunit\n"
    )
    (wf_dir / "ci.yml").write_text(after)
    diff_text = (
        "@@ -4,5 +4,4 @@\n   phpunit:\n     runs-on: ubuntu-latest\n"
        "     steps:\n       - run: phpunit\n-      - run: lint\n"
    )

    def fake_git(repo_path, *args, **kwargs):
        if args and args[0] == "diff":
            if "--name-only" in args:
                return ".github/workflows/ci.yml\0"
            return diff_text
        if args and args[0] == "show":
            return before
        return ""

    import robotsix_mill.scm.vcs.git_ops as _git_ops_mod
    import robotsix_mill.stages.merge as _merge_mod

    monkeypatch.setattr(_git_ops_mod, "_git", fake_git)
    monkeypatch.setattr(
        _merge_mod, "_workspace_repo_dir", lambda ctx, ticket: str(repo)
    )

    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t)

    out = MergeStage().run(t, ctx)
    assert out.next_state is State.HUMAN_MR_APPROVAL
    assert merge_called == []


# ============================================================
# G. Approved-diff sentinel: no re-trip on merge retries
# ============================================================


def _approved_diff_hash(files):
    """Compute the merge gate's content-stable PR diff fingerprint."""
    import hashlib
    import json

    pairs = sorted((f.get("path", ""), f.get("sha", "")) for f in files)
    return hashlib.sha256(json.dumps(pairs, sort_keys=True).encode()).hexdigest()


def _write_approved_diff_sentinel(ctx, ticket, files):
    """Write the approved-diff sentinel as if a human approved ``files``."""
    art = ctx.service.workspace(ticket).artifacts_dir
    art.mkdir(parents=True, exist_ok=True)
    art.joinpath("approved_diff_hash.txt").write_text(
        _approved_diff_hash(files), encoding="utf-8"
    )


def _zero_pr_files_backoff(monkeypatch):
    """Zero the merge gate's pr-files retry backoff for failure-path tests."""
    import robotsix_mill.stages.merge.pr_baseline as _pr_baseline

    monkeypatch.setattr(_pr_baseline, "_PR_FILES_FETCH_RETRY_DELAY_S", 0.0)


def test_waiting_auto_merge_reenqueue_with_approved_diff_skips_gate(
    tmp_path, monkeypatch
):
    """A re-enqueued WAITING_AUTO_MERGE PR whose workflow diff a human
    already approved must NOT re-trip the sensitive-path gate — it
    auto-merges instead of looping back to HUMAN_MR_APPROVAL."""
    ctx = _gh(tmp_path, auto_merge_enabled="true", review_enabled="true")
    files = [{"path": ".github/workflows/deploy.yml", "sha": "aaaa1111"}]
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "open",
            "url": "u",
            "mergeable": True,
            "sha": "abc1234",
            "author": "mill-bot",
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch: {"conclusion": "success", "failing": []},
    )
    merge_called = []
    monkeypatch.setattr(
        github.GitHubForge,
        "merge_pr",
        lambda self, *, source_branch: merge_called.append(1) or {"merged": True},
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_files",
        lambda self, *, source_branch: files,
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "get_authenticated_user_login",
        lambda self: "mill-bot",
    )
    _mock_workflow_diff(monkeypatch, "+permissions: write-all\n")

    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t)
    _write_approved_diff_sentinel(ctx, t, files)  # human approved this diff
    ctx.service.transition(t.id, State.WAITING_AUTO_MERGE, note="re-enqueued")
    t = ctx.service.get(t.id)

    out = MergeStage().run(t, ctx)
    assert out.next_state is State.DONE
    assert merge_called


def test_waiting_auto_merge_changed_diff_still_requires_fresh_approval(
    tmp_path, monkeypatch
):
    """When the workflow diff fingerprint changed since the last approval,
    the gate must re-trip — a stale approval must not auto-merge new
    content."""
    ctx = _gh(tmp_path, auto_merge_enabled="true", review_enabled="true")
    files = [{"path": ".github/workflows/deploy.yml", "sha": "aaaa1111"}]
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "open",
            "url": "u",
            "mergeable": True,
            "sha": "abc1234",
            "author": "mill-bot",
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch: {"conclusion": "pending", "failing": []},
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_files",
        lambda self, *, source_branch: files,
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_review_status",
        lambda self, *, source_branch: None,
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "get_authenticated_user_login",
        lambda self: "mill-bot",
    )
    _mock_workflow_diff(monkeypatch, "+permissions: write-all\n")

    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t)
    # Approval was for a DIFFERENT diff than the PR currently carries.
    _write_approved_diff_sentinel(
        ctx, t, [{"path": ".github/workflows/deploy.yml", "sha": "deadbeef"}]
    )
    ctx.service.transition(t.id, State.WAITING_AUTO_MERGE, note="re-enqueued")
    t = ctx.service.get(t.id)

    out = MergeStage().run(t, ctx)
    assert out.next_state is State.HUMAN_MR_APPROVAL


def test_human_mr_approval_prior_approval_survives_pr_files_fetch_failure(
    tmp_path, monkeypatch
):
    """A transient 'failed to fetch PR file list' must NOT discard a prior
    approval: with a stored approved-diff sentinel the destructive-workflow
    gate is skipped instead of looping the ticket back through approval."""
    _zero_pr_files_backoff(monkeypatch)
    ctx = _gh(tmp_path, auto_merge_enabled="true", review_enabled="true")
    files = [{"path": ".github/workflows/deploy.yml", "sha": "aaaa1111"}]

    def _pr_files_boom(*args, **kwargs):
        raise RuntimeError("transient forge failure")

    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "open",
            "url": "u",
            "mergeable": True,
            "sha": "abc1234",
            "author": "mill-bot",
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch: {"conclusion": "success", "failing": []},
    )
    merge_called = []
    monkeypatch.setattr(
        github.GitHubForge,
        "merge_pr",
        lambda self, *, source_branch: merge_called.append(1) or {"merged": True},
    )
    monkeypatch.setattr(github.GitHubForge, "pr_files", _pr_files_boom)
    monkeypatch.setattr(
        github.GitHubForge,
        "get_authenticated_user_login",
        lambda self: "mill-bot",
    )
    _mock_workflow_diff(monkeypatch, "+permissions: write-all\n")

    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t)
    _write_approved_diff_sentinel(ctx, t, files)

    out = MergeStage().run(t, ctx)
    assert out.next_state is State.DONE
    assert merge_called


def test_waiting_auto_merge_prior_approval_survives_pr_files_fetch_failure(
    tmp_path, monkeypatch
):
    """The WAITING_AUTO_MERGE re-enqueue path must also honor a prior
    approval when the PR file list fetch is transiently failing — it must
    not push the ticket back into the approval loop."""
    _zero_pr_files_backoff(monkeypatch)
    ctx = _gh(tmp_path, auto_merge_enabled="true", review_enabled="true")
    files = [{"path": ".github/workflows/deploy.yml", "sha": "aaaa1111"}]

    def _pr_files_boom(*args, **kwargs):
        raise RuntimeError("transient forge failure")

    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "open",
            "url": "u",
            "mergeable": True,
            "sha": "abc1234",
            "author": "mill-bot",
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch: {"conclusion": "success", "failing": []},
    )
    merge_called = []
    monkeypatch.setattr(
        github.GitHubForge,
        "merge_pr",
        lambda self, *, source_branch: merge_called.append(1) or {"merged": True},
    )
    monkeypatch.setattr(github.GitHubForge, "pr_files", _pr_files_boom)
    monkeypatch.setattr(
        github.GitHubForge,
        "get_authenticated_user_login",
        lambda self: "mill-bot",
    )
    _mock_workflow_diff(monkeypatch, "+permissions: write-all\n")

    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t)
    _write_approved_diff_sentinel(ctx, t, files)
    ctx.service.transition(t.id, State.WAITING_AUTO_MERGE, note="re-enqueued")
    t = ctx.service.get(t.id)

    out = MergeStage().run(t, ctx)
    assert out.next_state is State.DONE
    assert merge_called


def test_auto_merge_pr_files_transient_failure_retries_then_recovers(
    tmp_path, monkeypatch
):
    """A transient 'failed to fetch PR file list' is retried with bounded
    backoff before the content gate runs: once the fetch recovers, the gate
    evaluates the diff normally and the change auto-merges instead of being
    parked behind human review for one transient error."""
    ctx = _gh(tmp_path, auto_merge_enabled="true", review_enabled="true")
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "open",
            "url": "u",
            "mergeable": True,
            "sha": "abc1234",
            "author": "mill-bot",
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch: {"conclusion": "success", "failing": []},
    )
    merge_called = []
    monkeypatch.setattr(
        github.GitHubForge,
        "merge_pr",
        lambda self, *, source_branch: merge_called.append(1) or {"merged": True},
    )
    attempts: list[str] = []

    def _flaky_pr_files(self, *, source_branch):
        attempts.append(source_branch)
        if len(attempts) < 3:
            raise RuntimeError("transient forge failure")
        return [{"path": ".github/workflows/ci.yml"}]

    monkeypatch.setattr(github.GitHubForge, "pr_files", _flaky_pr_files)
    monkeypatch.setattr(
        github.GitHubForge,
        "get_authenticated_user_login",
        lambda self: "mill-bot",
    )
    _mock_workflow_diff(
        monkeypatch,
        "+python-version: ['3.10', '3.12']\n+  matrix:\n+    include: []\n",
    )
    _zero_pr_files_backoff(monkeypatch)

    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t)

    out = MergeStage().run(t, ctx)
    assert out.next_state is State.DONE
    assert merge_called
    # Two failed attempts then one successful — the bounded retry loop
    # (not the conservative verdict) absorbed the transient failure.
    assert len(attempts) == 3


def test_auto_merge_pr_files_persistent_failure_still_fails_closed(
    tmp_path, monkeypatch
):
    """When every bounded retry fails, the gate still fails closed: the PR
    is escalated to HUMAN_MR_APPROVAL with the conservative 'failed to
    fetch PR file list' verdict — retries are a transient-resilience
    measure, not a way to auto-merge without knowing the PR's file set."""
    ctx = _gh(tmp_path, auto_merge_enabled="true", review_enabled="true")
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch: {
            "merged": False,
            "state": "open",
            "url": "u",
            "mergeable": True,
            "sha": "abc1234",
            "author": "mill-bot",
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch: {"conclusion": "success", "failing": []},
    )
    merge_called = []
    monkeypatch.setattr(
        github.GitHubForge,
        "merge_pr",
        lambda self, *, source_branch: merge_called.append(1) or {"merged": True},
    )
    attempts: list[str] = []

    def _always_boom(self, *, source_branch):
        attempts.append(source_branch)
        raise RuntimeError("transient forge failure")

    monkeypatch.setattr(github.GitHubForge, "pr_files", _always_boom)
    monkeypatch.setattr(
        github.GitHubForge,
        "get_authenticated_user_login",
        lambda self: "mill-bot",
    )
    _zero_pr_files_backoff(monkeypatch)

    t = _human_mr_approval(ctx)
    _write_review_artifact(ctx, t)

    out = MergeStage().run(t, ctx)
    assert out.next_state is State.HUMAN_MR_APPROVAL
    assert merge_called == []
    # 3 bounded retries from the merge gate's fetch, 1 extra probe from the
    # approved-diff fingerprint check — no unbounded retry loop.
    assert len(attempts) == 4
