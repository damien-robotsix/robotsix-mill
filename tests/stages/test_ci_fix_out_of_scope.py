"""Tests for the CIFixStage (FIXING_CI → IMPLEMENT_COMPLETE | BLOCKED)."""

import json

import pytest

from robotsix_mill.agents.ci_fixing import CiFixResult
from robotsix_mill.config import Settings
from robotsix_mill.core import db
from robotsix_mill.core.models import SourceKind
from robotsix_mill.core.service import TicketService
from robotsix_mill.core.states import State
from robotsix_mill.scm.forge import github
from robotsix_mill.scm.vcs import git_ops
from robotsix_mill.stages import StageContext
from robotsix_mill.stages.base import Outcome
from robotsix_mill.stages.ci_fix import (
    CIFixStage,
    _oos_seen_key,
    _save_oos_seen,
)
from robotsix_mill.stages.ci_fix_helpers import (
    UPSTREAM_CI_BLOCK_MARKER,
    _build_failing_summary,
    _format_alert_summary_block,
    _partition_alerts_by_diff,
    _read_counter,
    _write_counter,
)

# ---------------------------------------------------------------------------
# Module-level autouse fixture: prevent any test from accidentally running
# real git fetch / push operations during the proactive-rebase step added
# in _resolve_clone_and_status.  Without this, git fetch against a fake
# forge URL hangs until the suite's 300s timeout, producing rc=124.
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _mock_proactive_rebase_git_ops(monkeypatch):
    """Stub every git operation in ci_fix that would touch the real network
    so no test ever hangs waiting for a remote.

    * ``try_rebase_onto`` → ``False`` (nothing to rebase)
    * ``push`` → no-op
    * ``head_sha`` → ``"abc123"`` (fake commit SHA)
    * ``ls_remote_sha`` → ``None`` (no remote branch — skips empty-commit path)
    * ``empty_commit`` → no-op
    * ``reconcile_with_remote_pr`` → ``SYNCED`` (no foreign commits)
    * ``post_push_check`` → ``PASS`` (push landed cleanly)
    * ``try_rebase_onto_branch`` → ``True`` (auto-retry rebase succeeds)
    * ``push_with_lease`` → no-op (auto-retry re-push)

    Tests that need different behaviour override the relevant stub with
    their own ``monkeypatch.setattr`` — call-verification assertions (e.g.
    counting calls) continue to work because ``monkeypatch`` is function-
    scoped and later ``setattr`` calls simply overwrite the earlier stub.
    """
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.git_ops.try_rebase_onto",
        lambda *a, **k: False,
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.git_ops.push",
        lambda *a, **k: None,
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.git_ops.head_sha",
        lambda repo: "abc123",
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.git_ops.ls_remote_sha",
        lambda remote_url, ref, token=None: None,
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.git_ops.empty_commit",
        lambda repo, message: None,
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.git_ops.reconcile_with_remote_pr",
        lambda repo, remote_url, branch, token: git_ops.ReconcileResult.SYNCED,
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.git_ops.post_push_check",
        lambda repo, branch, target, remote_url, token: git_ops.PostPushResult.PASS,
    )
    # Auto-retry path (NOT_LANDED recovery): rebase succeeds, re-push no-op.
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.git_ops.try_rebase_onto_branch",
        lambda *a, **k: True,
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.git_ops.push_with_lease",
        lambda *a, **k: None,
    )


def _ctx(tmp_path, **env):
    db.reset_engine()
    env.setdefault("data_dir", str(tmp_path / "data"))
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
        ),
    )


def _fixing_ci(ctx):
    t = ctx.service.create("x", "y")
    for st in (
        State.READY,
        State.DELIVERABLE,
        State.IMPLEMENT_COMPLETE,
        State.FIXING_CI,
    ):
        ctx.service.transition(t.id, st)
    ctx.service.set_branch(t.id, f"mill/{t.id}")
    return ctx.service.get(t.id)


def _gh(tmp_path, **extra):
    return _ctx(
        tmp_path,
        forge_kind="github",
        FORGE_TOKEN="t",
        forge_remote_url="https://github.com/o/r.git",
        **extra,
    )


def _setup_repo(ctx, ticket):
    """Create a minimal .git in the workspace so _workspace_repo_dir succeeds."""
    repo_dir = ctx.service.workspace(ticket).dir / "repo"
    repo_dir.mkdir(parents=True, exist_ok=True)
    (repo_dir / ".git").mkdir(exist_ok=True)
    return str(repo_dir)


# ---------------------------------------------------------------------------
# OUT_OF_SCOPE → spawn fix ticket + park + auto-resume
# ---------------------------------------------------------------------------


def _oos_forge(
    monkeypatch,
    *,
    alert_paths=("src/pkg/__init__.py",),
    pr_paths=("src/other.py",),
):
    """Wire the forge seams for an OUT_OF_SCOPE run (failing CI + a sha).

    Also wires the code-scanning + pr_files seams the deterministic in-diff
    guard consumes. By default the alert path is NOT among the PR's changed
    files (all-untouched), so the guard falls through to the spawn path.
    """
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch, require_checks=False: {
            "conclusion": "failure",
            "failing": [
                {"name": "CodeQL", "summary": "alert", "text": None, "annotations": []}
            ],
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch, require_checks=False: {"sha": "abc123"},
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "list_code_scanning_alerts",
        lambda self, *, source_branch, require_checks=False: [
            {
                "rule": "py/clear-text-logging",
                "severity": "high",
                "path": p,
                "line": 3,
                "message": "alert",
            }
            for p in alert_paths
        ],
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_files",
        lambda self, *, source_branch, require_checks=False: [
            {"path": p, "status": "modified", "additions": 1, "deletions": 0}
            for p in pr_paths
        ],
    )


def _oos_result(**over):
    kwargs = {
        "status": "OUT_OF_SCOPE",
        "summary": "repo debt — not this ticket's diff",
        "out_of_scope_reason": "alert lives in __init__.py, outside this ticket's diff",
        "failing_check": "py/clear-text-logging",
        "required_change_area": "src/pkg/__init__.py",
    }
    kwargs.update(over)
    return CiFixResult(**kwargs)


def test_partition_alerts_by_diff_splits_in_and_out_of_scope():
    """In-diff alerts land in in_scope; untouched and empty-path alerts land
    in out_of_scope (AC2)."""
    in_diff = {"rule": "py/x", "path": "src/a.py", "line": 1}
    untouched = {"rule": "py/y", "path": "src/b.py", "line": 2}
    no_path = {"rule": "py/z", "path": "", "line": 3}
    missing_path = {"rule": "py/w", "line": 4}
    changed = {"src/a.py", "src/c.py"}

    in_scope, out_of_scope = _partition_alerts_by_diff(
        [in_diff, untouched, no_path, missing_path], changed
    )
    assert in_scope == [in_diff]
    assert out_of_scope == [untouched, no_path, missing_path]


def test_build_failing_summary_labels_in_diff_alert():
    """When changed_paths is provided, in-diff alerts are labelled 'must fix'
    with the rule id + path:line and the explicit in-scope directive (AC3)."""
    out = _build_failing_summary(
        failing=[{"name": "CodeQL"}],
        log_text="",
        alerts=[
            {
                "rule": "py/unused-global-variable",
                "severity": "warning",
                "path": "src/pkg/mod.py",
                "line": 12,
                "message": "unused",
            }
        ],
        changed_paths={"src/pkg/mod.py"},
    )
    assert "py/unused-global-variable" in out
    assert "src/pkg/mod.py:12" in out
    assert (
        "are located in THIS PR's own changed files and MUST be fixed in-scope" in out
    )
    assert "IN THIS PR'S DIFF — must fix" in out


# ---------------------------------------------------------------------------
# _format_alert_summary_block — fail-loud on empty CodeQL
# ---------------------------------------------------------------------------


def test_format_alert_summary_block_empty_codeql_failing_emits_notice():
    """When CodeQL is failing and alerts are empty, emit a could-not-retrieve
    notice instead of a silent empty string."""
    result = _format_alert_summary_block(None, codeql_failing=True)
    assert "could not be retrieved" in result
    assert "code-scanning API" in result


def test_format_alert_summary_block_empty_no_codeql_returns_empty():
    """When CodeQL is not the only failing check, empty alerts still return
    an empty string (backward-compatible)."""
    assert _format_alert_summary_block([]) == ""
    assert _format_alert_summary_block(None) == ""
    assert _format_alert_summary_block([], codeql_failing=False) == ""


def test_build_failing_summary_codeql_failing_no_alerts():
    """Full integration: when every failing check is CodeQL but alerts are
    empty, the fail-loud notice appears in _build_failing_summary output."""
    out = _build_failing_summary(
        failing=[{"name": "CodeQL / Analyze (python)"}],
        log_text="",
        alerts=[],
    )
    assert "could not be retrieved" in out
    assert "code-scanning API" in out


def test_all_in_diff_alerts_suppress_dependency_fixer(tmp_path, monkeypatch):
    """All alerts inside the PR's own diff → no dependency fixer spawned, route
    back to IMPLEMENT_COMPLETE for an in-scope re-run, no force-push (AC1)."""
    ctx = _gh(tmp_path)
    _oos_forge(
        monkeypatch,
        alert_paths=("src/pkg/mod.py",),
        pr_paths=("src/pkg/mod.py",),
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.run_ci_fix_agent",
        lambda **k: _oos_result(),
    )
    push_calls = []
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.git_ops.push_with_lease",
        lambda *a, **k: push_calls.append(1),
    )

    t = _fixing_ci(ctx)
    _setup_repo(ctx, t)

    out = CIFixStage().run(t, ctx)
    assert out.next_state is State.IMPLEMENT_COMPLETE
    assert ctx.service.recent_proposals_for(SourceKind.CI_FIX_DEPENDENCY) == []
    assert push_calls == []


def test_alerts_in_added_files_classify_in_scope_no_spawn(tmp_path, monkeypatch):
    """274d's exact shape: every CodeQL alert lives in a file the PR ADDED
    (pr_files status='added'). _pr_changed_paths keeps added files, so the
    alerts classify in-scope → no CI_FIX_DEPENDENCY fixer is spawned, the
    agent's OUT_OF_SCOPE verdict is overridden back to IMPLEMENT_COMPLETE,
    and the branch is never pushed."""
    ctx = _gh(tmp_path)
    added = "src/pkg/new_mod.py"
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch, require_checks=False: {
            "conclusion": "failure",
            "failing": [
                {"name": "CodeQL", "summary": "alert", "text": None, "annotations": []}
            ],
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch, require_checks=False: {"sha": "abc123"},
    )
    # 274d: 16x unused-global + 4x empty-except, ALL in the PR's added files.
    monkeypatch.setattr(
        github.GitHubForge,
        "list_code_scanning_alerts",
        lambda self, *, source_branch, require_checks=False: (
            [
                {
                    "rule": "py/unused-global-variable",
                    "severity": "warning",
                    "path": added,
                    "line": i,
                    "message": "unused global",
                }
                for i in range(16)
            ]
            + [
                {
                    "rule": "py/empty-except",
                    "severity": "warning",
                    "path": added,
                    "line": 100 + i,
                    "message": "empty except",
                }
                for i in range(4)
            ]
        ),
    )
    # The alert file is an ADDED file in the PR (status='added').
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_files",
        lambda self, *, source_branch, require_checks=False: [
            {"path": added, "status": "added", "additions": 40, "deletions": 0}
        ],
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.run_ci_fix_agent",
        lambda **k: _oos_result(),
    )
    push_calls = []
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.git_ops.push_with_lease",
        lambda *a, **k: push_calls.append(1),
    )

    t = _fixing_ci(ctx)
    _setup_repo(ctx, t)

    out = CIFixStage().run(t, ctx)
    assert out.next_state is State.IMPLEMENT_COMPLETE
    assert ctx.service.recent_proposals_for(SourceKind.CI_FIX_DEPENDENCY) == []
    assert push_calls == []


def test_out_of_scope_description_names_untouched_alert(tmp_path, monkeypatch):
    """The spawned out-of-scope ticket's description names the untouched
    alert's rule id + path (AC3)."""
    ctx = _gh(tmp_path)
    _oos_forge(
        monkeypatch,
        alert_paths=("src/untouched.py",),
        pr_paths=("src/other.py",),
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.run_ci_fix_agent",
        lambda **k: _oos_result(),
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.git_ops.push_with_lease",
        lambda *a, **k: None,
    )

    t = _fixing_ci(ctx)
    _setup_repo(ctx, t)

    out = CIFixStage().run(t, ctx)
    assert out.next_state is State.BLOCKED
    fix = ctx.service.recent_proposals_for(SourceKind.CI_FIX_DEPENDENCY)[0]
    desc = ctx.service.workspace(fix).read_description()
    assert "py/clear-text-logging" in desc
    assert "src/untouched.py" in desc


def test_out_of_scope_fix_ticket_spec_owns_the_bump(tmp_path, monkeypatch):
    """The spawned ci_fix_dependency ticket's spec must instruct ITS implement
    pass to perform the change — even when the LLM put self-delegating "handled
    by a dedicated ci_fix_dependency ticket" wording into required_change_area.

    Regression (ci-fix-noop-close-without-verifying-advisory-resolved,
    robotsix-http 20261118T180519Z-…-2dfb): the routing spec said the bump was
    handled by a sibling ticket that does not exist, so implement closed with an
    empty diff and the advisory stayed red on main."""
    ctx = _gh(tmp_path)
    _oos_forge(monkeypatch)
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.run_ci_fix_agent",
        lambda **k: _oos_result(
            required_change_area=(
                "uv.lock (bump opentelemetry-api to >=1.45.2 via "
                "`uv lock --upgrade-package opentelemetry-api`) — handled by a "
                "dedicated ci_fix_dependency ticket"
            )
        ),
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.git_ops.push_with_lease",
        lambda *a, **k: None,
    )

    t = _fixing_ci(ctx)
    _setup_repo(ctx, t)

    out = CIFixStage().run(t, ctx)
    assert out.next_state is State.BLOCKED
    fix = ctx.service.recent_proposals_for(SourceKind.CI_FIX_DEPENDENCY)[0]
    desc = ctx.service.workspace(fix).read_description()
    # The concrete command survives verbatim…
    assert "`uv lock --upgrade-package opentelemetry-api`" in desc
    # …but the self-delegating ownership gap is neutralized: the spawned
    # ticket states plainly that IT is the fix and implement must run the bump.
    assert "**This ticket IS the dependency fix.**" in desc
    assert "BY THIS TICKET's implement pass" in desc
    assert "Do not treat it as handled elsewhere" in desc


_FIXTURE_JOB_LOG = "\n".join(
    [
        "### Job: Tests (id=1) — failing step: Run tests",
        "2026-10-28T03:20:00.0000000Z Resolved 120 packages in 1.2s",
        "2026-10-28T03:20:01.0000000Z  + anyio==4.14.2",
        "2026-10-28T03:20:01.0000000Z  + pytest==9.1.1",
        *[f"2026-10-28T03:20:02.0000000Z filler line {i}" for i in range(100)],
        (
            "2026-10-28T03:20:03.0000000Z platform linux -- Python 3.14.0, "
            "pytest-9.1.1, pluggy-1.6.0"
        ),
        (
            "2026-10-28T03:20:03.0000000Z pytest.PytestRemovedIn10Warning: "
            "CallSpec2 is deprecated"
        ),
        "##[error]Process completed with exit code 1.",
    ]
)

# A Trivy-style container image scan failure: CVE + fixed version named in
# the log, like the robotsix-chat image-scan gap that kept spawning vague
# out-of-scope fix tickets (ci-fix-out-of-scope-spec-embeds-concrete-remediation).
_TRIVY_JOB_LOG_LINES = [
    "### Job: Scan (id=2) — failing step: Trivy image scan",
    "2026-11-06T10:00:00.0000000Z zlib1g (Debian 12.5)",
    "2026-11-06T10:00:00.0000000Z Total: 1 (UNKNOWN: 0, LOW: 0, MEDIUM: 0, HIGH: 1, CRITICAL: 0)",
    "2026-11-06T10:00:01.0000000Z CVE-2026-109518 (HIGH): zlib1g 1:1.2.13.dfsg-1",
    "2026-11-06T10:00:01.0000000Z Fixed Version: 1:1.2.13.dfsg-2",
    "2026-11-06T10:00:02.0000000Z Dockerfile: apt install --no-install-recommends zlib1g",
    "##[error]Process completed with exit code 1.",
]
_TRIVY_JOB_LOG = "\n".join(_TRIVY_JOB_LOG_LINES)


def test_out_of_scope_description_carries_failing_run_evidence(tmp_path, monkeypatch):
    """The spawned dependency ticket carries the failing run URL, the
    installed-package lines and the failing-step error excerpt, so its
    implement/review stages never guess (or ask_user) about the CI env."""
    ctx = _gh(tmp_path)
    _oos_forge(monkeypatch, alert_paths=("src/untouched.py",))
    run_url = "https://github.com/o/r/actions/runs/40624810165"
    monkeypatch.setattr(
        github.GitHubForge,
        "list_workflow_runs",
        lambda self, **k: [
            {
                "id": 40624810165,
                "name": "CI",
                "conclusion": "failure",
                "html_url": run_url,
            }
        ],
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "fetch_workflow_job_logs",
        lambda self, **k: _FIXTURE_JOB_LOG,
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.run_ci_fix_agent",
        lambda **k: _oos_result(),
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.git_ops.push_with_lease",
        lambda *a, **k: None,
    )

    t = _fixing_ci(ctx)
    _setup_repo(ctx, t)

    out = CIFixStage().run(t, ctx)
    assert out.next_state is State.BLOCKED
    fix = ctx.service.recent_proposals_for(SourceKind.CI_FIX_DEPENDENCY)[0]
    desc = ctx.service.workspace(fix).read_description()
    assert "## Failing run evidence" in desc
    evidence = desc.split("## Failing run evidence", 1)[1]
    assert run_url in evidence
    assert "+ pytest==9.1.1" in evidence
    assert "+ anyio==4.14.2" in evidence
    assert "pytest-9.1.1" in evidence
    assert "PytestRemovedIn10Warning" in evidence
    assert "CallSpec2" in evidence
    # Excerpt is bounded to the log tail.
    assert "filler line 0\n" not in evidence
    assert "filler line 99" in evidence


def test_out_of_scope_spawned_spec_carries_concrete_remediation(tmp_path, monkeypatch):
    """A Trivy-style image-scan failure spawns a fix ticket whose spec
    deterministically embeds the failing run id and the CVEs the log names —
    never "depends on which CVE Trivy reports"."""
    ctx = _gh(tmp_path)
    _oos_forge(monkeypatch, alert_paths=("src/untouched.py",))
    run_url = "https://github.com/o/r/actions/runs/40624810165"
    monkeypatch.setattr(
        github.GitHubForge,
        "list_workflow_runs",
        lambda self, **k: [
            {
                "id": 40624810165,
                "name": "Scan",
                "conclusion": "failure",
                "html_url": run_url,
            }
        ],
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "fetch_workflow_job_logs",
        lambda self, **k: _TRIVY_JOB_LOG,
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.run_ci_fix_agent",
        lambda **k: _oos_result(),
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.git_ops.push_with_lease",
        lambda *a, **k: None,
    )

    t = _fixing_ci(ctx)
    _setup_repo(ctx, t)

    out = CIFixStage().run(t, ctx)
    assert out.next_state is State.BLOCKED
    fix = ctx.service.recent_proposals_for(SourceKind.CI_FIX_DEPENDENCY)[0]
    desc = ctx.service.workspace(fix).read_description()
    remediation = desc.split("## Concrete remediation from the failing run", 1)[1]
    assert "fetch_ci_logs(run_id=" in remediation
    assert "`40624810165`" in remediation
    assert "CVE-2026-109518" in remediation
    assert "CVE-2026-109518" in desc  # also in the evidence excerpt


def test_out_of_scope_reuse_enriches_existing_fix_and_redrives_blocked(
    tmp_path, monkeypatch
):
    """A later out-of-scope pass that knows the concrete CVE updates the
    EXISTING fix ticket's spec and re-drives it — no duplicate spawn, and
    the stuck BLOCKED anchor from a vague spec is re-enqueued."""
    ctx = _gh(tmp_path)
    _oos_forge(monkeypatch, alert_paths=("src/untouched.py",))
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.git_ops.push_with_lease",
        lambda *a, **k: None,
    )

    # First parent: no run log wired → vague spec, no remediation block.
    t1 = _fixing_ci(ctx)
    _setup_repo(ctx, t1)
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.run_ci_fix_agent",
        lambda **k: _oos_result(),
    )
    out1 = CIFixStage().run(t1, ctx)
    assert out1.next_state is State.BLOCKED
    fixes = ctx.service.recent_proposals_for(SourceKind.CI_FIX_DEPENDENCY)
    assert len(fixes) == 1
    fix = fixes[0]
    first_desc = ctx.service.workspace(fix).read_description()
    assert "## Concrete remediation from the failing run" not in first_desc

    # The fix ticket's implement pass could not act on the vague spec and
    # parked it BLOCKED — the stuck-anchor scenario.
    ctx.service.transition(fix.id, State.BLOCKED, note="spec too vague")

    # Second parent: the ci_fix pass fetched the Trivy log and knows the CVE.
    t2 = _fixing_ci(ctx)
    _setup_repo(ctx, t2)
    run_url = "https://github.com/o/r/actions/runs/40624810165"
    monkeypatch.setattr(
        github.GitHubForge,
        "list_workflow_runs",
        lambda self, **k: [
            {
                "id": 40624810165,
                "name": "Scan",
                "conclusion": "failure",
                "html_url": run_url,
            }
        ],
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "fetch_workflow_job_logs",
        lambda self, **k: _TRIVY_JOB_LOG,
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.run_ci_fix_agent",
        lambda **k: _oos_result(),
    )
    out2 = CIFixStage().run(t2, ctx)
    assert out2.next_state is State.BLOCKED

    # No duplicate: the single existing fix ticket was reused, its spec now
    # carries the concrete remediation, and it was re-driven to READY.
    fixes = ctx.service.recent_proposals_for(SourceKind.CI_FIX_DEPENDENCY)
    assert len(fixes) == 1
    updated = ctx.service.get(fix.id)
    assert updated.state is State.READY
    desc = ctx.service.workspace(fix).read_description()
    assert "## Concrete remediation from the failing run" in desc
    assert "CVE-2026-109518" in desc
    assert "40624810165" in desc
    # Both parents auto-resume from the single fix ticket.
    assert set(json.loads(updated.unblocks)) == {t1.id, t2.id}


def test_out_of_scope_same_cve_different_checks_reuses_one_fix(tmp_path, monkeypatch):
    """Two runs that fail DIFFERENT checks (so the check-name ci_fp
    fingerprint and the deterministic title never collide) but name the
    SAME CVE converge on one fix ticket via the new ci_cve: label instead
    of each spawning a sibling that rewrites the same .trivyignore entry
    (three PRs churning the one CVE-2026-97054 ignore, 2026-11-19)."""
    ctx = _gh(tmp_path)
    _oos_forge(monkeypatch, alert_paths=("src/untouched.py",))
    run_url = "https://github.com/o/r/actions/runs/40624810165"
    monkeypatch.setattr(
        github.GitHubForge,
        "list_workflow_runs",
        lambda self, **k: [
            {
                "id": 40624810165,
                "name": "Scan",
                "conclusion": "failure",
                "html_url": run_url,
            }
        ],
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "fetch_workflow_job_logs",
        lambda self, **k: _TRIVY_JOB_LOG,
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.run_ci_fix_agent",
        lambda **k: _oos_result(),
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.git_ops.push_with_lease",
        lambda *a, **k: None,
    )

    def fail_as(check_name):
        monkeypatch.setattr(
            github.GitHubForge,
            "check_status",
            lambda self, *, source_branch, require_checks=False: {
                "conclusion": "failure",
                "failing": [
                    {
                        "name": check_name,
                        "summary": "alert",
                        "text": None,
                        "annotations": [],
                    }
                ],
            },
        )

    # Parent 1 fails "docker-pr-scan", parent 2 fails "trivy / sandbox" —
    # different check names => different ci_fp fingerprint AND different
    # deterministic title, so only the shared CVE ci_cve: label (extracted
    # from the same _TRIVY_JOB_LOG) can dedup them.
    fail_as("docker-pr-scan")
    t1 = _fixing_ci(ctx)
    _setup_repo(ctx, t1)
    out1 = CIFixStage().run(t1, ctx)
    assert out1.next_state is State.BLOCKED
    fixes = ctx.service.recent_proposals_for(SourceKind.CI_FIX_DEPENDENCY)
    assert len(fixes) == 1

    fail_as("trivy / sandbox")
    t2 = _fixing_ci(ctx)
    _setup_repo(ctx, t2)
    out2 = CIFixStage().run(t2, ctx)
    assert out2.next_state is State.BLOCKED

    # No duplicate: the existing fix ticket was reused for the same CVE.
    fixes = ctx.service.recent_proposals_for(SourceKind.CI_FIX_DEPENDENCY)
    assert len(fixes) == 1
    fix = fixes[0]
    labels = json.loads(ctx.service.get(fix.id).labels)
    assert any(label.startswith("ci_cve:") for label in labels)
    # Both parents auto-resume from the single fix ticket.
    assert set(json.loads(ctx.service.get(fix.id).unblocks)) == {t1.id, t2.id}


def test_build_and_extract_failing_run_evidence_roundtrip():
    from robotsix_mill.stages.ci_fix_helpers import (
        build_failing_run_evidence,
        extract_failing_run_evidence,
    )

    summary = _build_failing_summary(
        failing=[{"name": "Tests"}],
        log_text="\n--- CI (run 1, url: https://github.com/o/r/actions/runs/1) ---\n"
        + _FIXTURE_JOB_LOG,
    )
    evidence = build_failing_run_evidence(summary)
    assert "https://github.com/o/r/actions/runs/1" in evidence
    body = f"## Spec\n\nx\n\n{evidence}\n## Later section\n\ny\n"
    extracted = extract_failing_run_evidence(body)
    assert extracted == evidence.strip()
    assert "Later section" not in extracted
    assert build_failing_run_evidence("## lint\n") == ""


def test_extract_run_ids_and_advisory_ids():
    """The concrete-remediation extractors pull the failing run id and the
    advisory/CVE ids the log names, and produce nothing for a failure that
    names neither (so a pure lint failure adds no remediation block)."""
    from robotsix_mill.stages.ci_fix_helpers import (
        build_concrete_remediation,
        extract_advisory_ids,
        extract_run_ids,
    )

    summary = (
        "**Run:** https://github.com/o/r/actions/runs/40624810165 (scan)\n"
        "CVE-2026-109518 (HIGH) — ghsa-2vrf-3vcr-5h65\n"
    )
    assert extract_run_ids(summary) == ["40624810165"]
    ids = extract_advisory_ids(summary)
    assert "CVE-2026-109518" in ids
    assert "GHSA-2vrf-3vcr-5h65" in ids  # GHSA canonical form, case-insensitive
    remediation = build_concrete_remediation(summary)
    assert "## Concrete remediation from the failing run" in remediation
    assert "40624810165" in remediation
    assert "fetch_ci_logs(run_id=" in remediation
    assert "CVE-2026-109518" in remediation
    assert "GHSA-2vrf-3vcr-5h65" in remediation
    assert build_concrete_remediation("## lint\nall checks pass") == ""
    assert extract_run_ids("no run url here") == []


def test_advisory_dedup_label_stable_and_order_independent():
    """The ci_cve: dedup label is stable across id order/case, distinct
    across different advisories, and 16-hex like the other ci labels — the
    same-CVE match key for out-of-scope spawns whose check names differ."""
    from robotsix_mill.stages.ci_fix_helpers import advisory_dedup_label

    label = advisory_dedup_label(["CVE-2026-97054"])
    assert label.startswith("ci_cve:")
    assert len(label) == len("ci_cve:") + 16
    assert all(c in "0123456789abcdef" for c in label[len("ci_cve:") :])
    # Case-insensitive and order-independent (mirrors extract_advisory_ids).
    assert advisory_dedup_label(["CVE-2026-97054"]) == advisory_dedup_label(
        ["cve-2026-97054"]
    )
    assert advisory_dedup_label(["GHSA-2vrf-3vcr-5h65", "CVE-2026-109518"]) == (
        advisory_dedup_label(["CVE-2026-109518", "ghsa-2vrf-3vcr-5h65"])
    )
    # Different advisory => different label.
    assert advisory_dedup_label(["CVE-2026-97054"]) != advisory_dedup_label(
        ["CVE-2026-97055"]
    )


def test_out_of_scope_spawns_fix_ticket_and_parks(tmp_path, monkeypatch):
    """An OUT_OF_SCOPE verdict creates exactly one fix ticket, wires
    depends_on/unblocks both ways, parks the original to BLOCKED, and never
    pushes."""
    ctx = _gh(tmp_path)
    _oos_forge(monkeypatch)
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.run_ci_fix_agent",
        lambda **k: _oos_result(),
    )
    push_calls = []
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.git_ops.push_with_lease",
        lambda *a, **k: push_calls.append(1),
    )

    t = _fixing_ci(ctx)
    _setup_repo(ctx, t)

    out = CIFixStage().run(t, ctx)
    assert out.next_state is State.BLOCKED
    assert "out of scope" in out.note
    # The OUT_OF_SCOPE path never force-pushes.
    assert push_calls == []

    # Exactly one fix ticket on the same board.
    fixes = ctx.service.recent_proposals_for(SourceKind.CI_FIX_DEPENDENCY)
    assert len(fixes) == 1
    fix = fixes[0]
    assert fix.board_id == "test-board"
    assert fix.source == SourceKind.CI_FIX_DEPENDENCY

    # Dependency wired both directions.
    # depends_on is cleared after spawn_dependency_fix so the operator's
    # resume-blocked is not blocked by the dependency check in
    # _process_ticket_inner.  The unblocks relationship on the fix ticket
    # is sufficient for auto-resume.
    orig = ctx.service.get(t.id)
    assert (orig.depends_on or "") == "" or json.loads(orig.depends_on) == []
    assert json.loads(fix.unblocks) == [t.id]


def test_out_of_scope_is_idempotent_across_cycles(tmp_path, monkeypatch):
    """A second OUT_OF_SCOPE cycle with the same failing_check +
    required_change_area (while the fix ticket is still open) reuses the
    existing ticket instead of creating a duplicate."""
    ctx = _gh(tmp_path)
    _oos_forge(monkeypatch)
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.run_ci_fix_agent",
        lambda **k: _oos_result(),
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.git_ops.push_with_lease",
        lambda *a, **k: None,
    )

    t = _fixing_ci(ctx)
    _setup_repo(ctx, t)

    out1 = CIFixStage().run(t, ctx)
    assert out1.next_state is State.BLOCKED
    out2 = CIFixStage().run(t, ctx)
    assert out2.next_state is State.BLOCKED

    fixes = ctx.service.recent_proposals_for(SourceKind.CI_FIX_DEPENDENCY)
    assert len(fixes) == 1


def test_out_of_scope_dedups_across_parent_tickets(tmp_path, monkeypatch):
    """Parents failing on the same repo-level check share ONE fix ticket.

    Regression (2026-09-01): the dedup fingerprint hashed the raw summary
    (embedding per-branch head_sha/URLs) and the title embedded LLM
    wording, so six parents parked on one repo-wide parse failure each
    spawned their own duplicate dependency ticket.  The fingerprint and
    title now derive from the failing check names, which are identical
    across parents regardless of branch head or verdict wording.
    """
    ctx = _gh(tmp_path)
    _oos_forge(monkeypatch)
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.git_ops.push_with_lease",
        lambda *a, **k: None,
    )

    t1 = _fixing_ci(ctx)
    _setup_repo(ctx, t1)
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.run_ci_fix_agent",
        lambda **k: _oos_result(),
    )
    out1 = CIFixStage().run(t1, ctx)
    assert out1.next_state is State.BLOCKED

    # Second parent: different branch head, different LLM wording.
    t2 = _fixing_ci(ctx)
    _setup_repo(ctx, t2)
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch, require_checks=False: {"sha": "def456"},
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.run_ci_fix_agent",
        lambda **k: _oos_result(
            failing_check="the CodeQL clear-text-logging alert",
            required_change_area="the shared logging helper (already correct here)",
        ),
    )
    out2 = CIFixStage().run(t2, ctx)
    assert out2.next_state is State.BLOCKED

    fixes = ctx.service.recent_proposals_for(SourceKind.CI_FIX_DEPENDENCY)
    assert len(fixes) == 1
    # Deterministic title from the check names, not the LLM verdict wording.
    assert "CodeQL" in fixes[0].title
    assert "shared logging helper" not in fixes[0].title
    # Both parents auto-resume when the single fix ticket completes.
    assert set(json.loads(fixes[0].unblocks)) == {t1.id, t2.id}


def test_out_of_scope_fix_done_auto_resumes_original(tmp_path, monkeypatch):
    """When the spawned fix ticket reaches DONE, _fire_unblocks resumes the
    parked original to FIXING_CI (the state it was parked from) — never
    DRAFT, which re-ran refine and re-gated an already-approved ticket."""
    ctx = _gh(tmp_path)
    _oos_forge(monkeypatch)
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.run_ci_fix_agent",
        lambda **k: _oos_result(),
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.git_ops.push_with_lease",
        lambda *a, **k: None,
    )

    t = _fixing_ci(ctx)
    _setup_repo(ctx, t)

    out = CIFixStage().run(t, ctx)
    assert out.next_state is State.BLOCKED
    # Simulate the worker applying the stage outcome (FIXING_CI → BLOCKED).
    ctx.service.transition(t.id, State.BLOCKED, note=out.note)

    fix = ctx.service.recent_proposals_for(SourceKind.CI_FIX_DEPENDENCY)[0]

    # Fix ticket completes → original resumes where it was parked.
    ctx.service.transition(fix.id, State.DONE)
    orig = ctx.service.get(t.id)
    assert orig.state is State.FIXING_CI
    assert orig.blocked_from is None
    states = [e.state for e in ctx.service.history(t.id)]
    assert State.DRAFT not in states[1:]
    assert states.count(State.HUMAN_ISSUE_APPROVAL) <= 1


def _merged_fix_then_rerun(
    tmp_path, monkeypatch, run_created_at, merge_sha=None, in_head=None
):
    """Spawn a fix, merge it (DONE), then re-enter OOS on the resumed parent
    with a failing run on the parent's head created at *run_created_at*.

    With *merge_sha*, the fix's DONE note cites a PR whose forge record
    carries that merge commit, and the ancestry check answers *in_head*.
    """
    ctx = _gh(tmp_path)
    _oos_forge(monkeypatch)
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.run_ci_fix_agent",
        lambda **k: _oos_result(),
    )
    t = _fixing_ci(ctx)
    _setup_repo(ctx, t)
    out = CIFixStage().run(t, ctx)
    assert out.next_state is State.BLOCKED
    ctx.service.transition(t.id, State.BLOCKED, note=out.note)
    fix = ctx.service.recent_proposals_for(SourceKind.CI_FIX_DEPENDENCY)[0]
    pr_url = "https://github.com/o/r/pull/9"
    ctx.service.transition(fix.id, State.DONE, note=f"merged: {pr_url}")
    assert ctx.service.get(t.id).state is State.FIXING_CI

    looked_up: list[str] = []
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status_by_url",
        lambda self, *, url: (
            looked_up.append(url)
            or ({"merged": True, "merge_commit_sha": merge_sha} if merge_sha else None)
        ),
    )
    ancestry: list[tuple[str, str]] = []
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix._merge_in_head",
        lambda repo, sha, head, target: ancestry.append((sha, head)) or in_head,
    )
    updates: list[str] = []
    monkeypatch.setattr(
        github.GitHubForge,
        "update_branch",
        lambda self, *, source_branch: updates.append(source_branch) or {},
    )

    monkeypatch.setattr(
        github.GitHubForge,
        "list_workflow_runs",
        lambda self, *, branch=None, head_sha=None: [
            {
                "id": 77,
                "head_sha": head_sha,
                "conclusion": "failure",
                "created_at": run_created_at,
            }
        ],
    )
    reruns: list[int] = []
    monkeypatch.setattr(
        github.GitHubForge,
        "rerun_workflow",
        lambda self, *, run_id: reruns.append(run_id) or {"rerun": True},
    )
    out2 = CIFixStage().run(ctx.service.get(t.id), ctx)
    assert looked_up == [pr_url]
    if merge_sha is None:
        assert ancestry == []
    if in_head is not None:
        assert ancestry and ancestry[0][0] == merge_sha
    reruns.extend(f"update:{b}" for b in updates)
    return ctx, t, fix, out2, reruns


def test_out_of_scope_fix_merged_after_run_reruns_ci_no_respawn(tmp_path, monkeypatch):
    """The failing run predates the merge of the ci_fp-matching fix: the red
    result is stale, so CI is re-run and no new dependency ticket spawned."""
    ctx, t, fix, out, reruns = _merged_fix_then_rerun(
        tmp_path, monkeypatch, "2000-01-01T00:00:00Z"
    )
    assert out.next_state is State.IMPLEMENT_COMPLETE
    assert reruns == [77]
    fixes = ctx.service.recent_proposals_for(SourceKind.CI_FIX_DEPENDENCY)
    assert [f.id for f in fixes] == [fix.id]
    notes = [e.note or "" for e in ctx.service.history(t.id)]
    assert any(f"out-of-scope fix {fix.id} already merged" in n for n in notes)


def test_out_of_scope_fix_merged_before_run_still_spawns(tmp_path, monkeypatch):
    """The failing run started after the fix merged: the failure genuinely
    recurred, so a new dependency ticket is spawned."""
    ctx, _t, fix, out, reruns = _merged_fix_then_rerun(
        tmp_path, monkeypatch, "2999-01-01T00:00:00Z"
    )
    assert out.next_state is State.BLOCKED
    assert reruns == []
    fixes = ctx.service.recent_proposals_for(SourceKind.CI_FIX_DEPENDENCY)
    assert len(fixes) == 2
    assert fix.id in {f.id for f in fixes}


def test_out_of_scope_fix_merged_not_in_head_refreshes_no_respawn(
    tmp_path, monkeypatch
):
    """The fix merged but its merge commit is not in the parent head: even
    though the failing run was created AFTER the merge, the failure is stale
    by construction — refresh the branch, do not spawn a duplicate fix."""
    ctx, t, fix, out, actions = _merged_fix_then_rerun(
        tmp_path, monkeypatch, "2999-01-01T00:00:00Z", "m3rge", in_head=False
    )
    assert out.next_state is State.IMPLEMENT_COMPLETE
    assert len(actions) == 1 and str(actions[0]).startswith("update:")
    fixes = ctx.service.recent_proposals_for(SourceKind.CI_FIX_DEPENDENCY)
    assert [f.id for f in fixes] == [fix.id]
    notes = [e.note or "" for e in ctx.service.history(t.id)]
    assert any(
        f"out-of-scope fix {fix.id} merged but not in head; refreshed branch" in n
        for n in notes
    )


def test_out_of_scope_fix_merged_in_head_still_fails_spawns(tmp_path, monkeypatch):
    """The fix's merge commit IS in the parent head and the run still fails:
    a genuine recurrence, so a new dependency ticket is spawned — even when
    the failing run predates the merge."""
    ctx, _t, fix, out, actions = _merged_fix_then_rerun(
        tmp_path, monkeypatch, "2000-01-01T00:00:00Z", "m3rge", in_head=True
    )
    assert out.next_state is State.BLOCKED
    assert actions == []
    fixes = ctx.service.recent_proposals_for(SourceKind.CI_FIX_DEPENDENCY)
    assert len(fixes) == 2
    assert fix.id in {f.id for f in fixes}


def test_merge_in_head_real_git(tmp_path):
    """_merge_in_head answers ancestry from the clone and None when a commit
    is unknown."""
    import subprocess

    from robotsix_mill.stages.ci_fix import _merge_in_head

    repo = tmp_path / "r"
    repo.mkdir()

    def git(*a):
        return subprocess.run(
            ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *a],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    git("init", "-q")
    git("commit", "-q", "--allow-empty", "-m", "base")
    base = git("rev-parse", "HEAD")
    git("commit", "-q", "--allow-empty", "-m", "fix")
    fix = git("rev-parse", "HEAD")
    git("checkout", "-q", "-b", "side", base)
    git("commit", "-q", "--allow-empty", "-m", "side")
    side = git("rev-parse", "HEAD")

    assert _merge_in_head(str(repo), base, side, "main") is True
    assert _merge_in_head(str(repo), fix, side, "main") is False
    assert _merge_in_head(str(repo), "0" * 40, side, "main") is None


def test_in_scope_done_still_pushes_no_fix_ticket(tmp_path, monkeypatch):
    """Regression: an in-scope DONE verdict still push-checks and returns
    IMPLEMENT_COMPLETE without spawning any out-of-scope fix ticket."""
    ctx = _gh(tmp_path)
    _oos_forge(monkeypatch)
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.run_ci_fix_agent",
        lambda **k: CiFixResult(status="DONE", summary="fixed"),
    )
    post_check_calls = []
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.git_ops.post_push_check",
        lambda repo, branch, target, remote_url, token: (
            post_check_calls.append(1) or git_ops.PostPushResult.PASS
        ),
    )

    t = _fixing_ci(ctx)
    _setup_repo(ctx, t)

    out = CIFixStage().run(t, ctx)
    assert out.next_state is State.IMPLEMENT_COMPLETE
    assert post_check_calls == [1]
    assert ctx.service.recent_proposals_for(SourceKind.CI_FIX_DEPENDENCY) == []


# ---------------------------------------------------------------------------
# OUT_OF_SCOPE on a stale branch → refresh instead of spawn
# ---------------------------------------------------------------------------


def test_out_of_scope_stale_branch_refreshes_no_spawn(tmp_path, monkeypatch):
    """A branch reporting mergeable_state == 'behind' is refreshed once via
    forge.update_branch instead of spawning a dependency fix."""
    ctx = _gh(tmp_path)
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch, require_checks=False: {
            "conclusion": "failure",
            "failing": [
                {"name": "CodeQL", "summary": "alert", "text": None, "annotations": []}
            ],
        },
    )
    # pr_status reports the branch is behind its base.
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch, require_checks=False: {
            "sha": "abc123",
            "mergeable": True,
            "mergeable_state": "behind",
        },
    )
    update_calls = []
    monkeypatch.setattr(
        github.GitHubForge,
        "update_branch",
        lambda self, *, source_branch, require_checks=False: (
            update_calls.append(source_branch)
            or {"updated": True, "reason": "update-branch accepted"}
        ),
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.run_ci_fix_agent",
        lambda **k: _oos_result(),
    )
    push_calls = []
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.git_ops.push_with_lease",
        lambda *a, **k: push_calls.append(1),
    )

    t = _fixing_ci(ctx)
    _setup_repo(ctx, t)

    out = CIFixStage().run(t, ctx)
    assert out.next_state is State.IMPLEMENT_COMPLETE
    assert update_calls == [f"mill/{t.id}"]
    # No dependency fix spawned and the parent's depends_on is unchanged.
    assert ctx.service.recent_proposals_for(SourceKind.CI_FIX_DEPENDENCY) == []
    orig = ctx.service.get(t.id)
    assert not orig.depends_on or json.loads(orig.depends_on) == []
    assert push_calls == []
    # Refresh counter recorded.
    refresh_path = (
        ctx.service.workspace(t).artifacts_dir / "ci_fix_refresh_attempts.txt"
    )
    assert _read_counter(refresh_path) == 1


def test_out_of_scope_clean_branch_spawns_fix(tmp_path, monkeypatch):
    """A branch reporting mergeable_state == 'clean' (up to date) spawns the
    dependency fix exactly as before — update_branch is never called."""
    ctx = _gh(tmp_path)
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch, require_checks=False: {
            "conclusion": "failure",
            "failing": [
                {"name": "CodeQL", "summary": "alert", "text": None, "annotations": []}
            ],
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch, require_checks=False: {
            "sha": "abc123",
            "mergeable": True,
            "mergeable_state": "clean",
        },
    )
    update_calls = []
    monkeypatch.setattr(
        github.GitHubForge,
        "update_branch",
        lambda self, *, source_branch, require_checks=False: (
            update_calls.append(source_branch) or {"updated": True}
        ),
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.run_ci_fix_agent",
        lambda **k: _oos_result(),
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.git_ops.push_with_lease",
        lambda *a, **k: None,
    )

    t = _fixing_ci(ctx)
    _setup_repo(ctx, t)

    out = CIFixStage().run(t, ctx)
    assert out.next_state is State.BLOCKED
    assert update_calls == []
    fixes = ctx.service.recent_proposals_for(SourceKind.CI_FIX_DEPENDENCY)
    assert len(fixes) == 1


def test_out_of_scope_stale_branch_refresh_capped_at_one(tmp_path, monkeypatch):
    """When the refresh counter is already >= 1, a still-behind branch does
    NOT re-call update_branch and falls through to the normal spawn path."""
    ctx = _gh(tmp_path)
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch, require_checks=False: {
            "conclusion": "failure",
            "failing": [
                {"name": "CodeQL", "summary": "alert", "text": None, "annotations": []}
            ],
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch, require_checks=False: {
            "sha": "abc123",
            "mergeable": True,
            "mergeable_state": "behind",
        },
    )
    update_calls = []
    monkeypatch.setattr(
        github.GitHubForge,
        "update_branch",
        lambda self, *, source_branch, require_checks=False: (
            update_calls.append(source_branch) or {"updated": True}
        ),
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.run_ci_fix_agent",
        lambda **k: _oos_result(),
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.git_ops.push_with_lease",
        lambda *a, **k: None,
    )

    t = _fixing_ci(ctx)
    _setup_repo(ctx, t)
    # Pre-seed the refresh counter so a prior refresh already happened.
    refresh_path = (
        ctx.service.workspace(t).artifacts_dir / "ci_fix_refresh_attempts.txt"
    )
    _write_counter(refresh_path, 1)

    out = CIFixStage().run(t, ctx)
    assert out.next_state is State.BLOCKED
    # No second update_branch call.
    assert update_calls == []
    fixes = ctx.service.recent_proposals_for(SourceKind.CI_FIX_DEPENDENCY)
    assert len(fixes) == 1


_GATE_CMD = "dart format --output=none --set-exit-if-changed ."


def test_self_introduced_gate_overrides_out_of_scope(tmp_path, monkeypatch):
    """OUT_OF_SCOPE for a gate the ticket's diff added never spawns a
    ci_fix_dependency ticket; the agent is told the debt is in scope."""
    ctx = _gh(tmp_path)
    _oos_forge(monkeypatch, alert_paths=())
    monkeypatch.setattr(
        github.GitHubForge, "list_code_scanning_alerts", lambda self, **k: []
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.self_introduced_gate_commands",
        lambda summary, repo_dir, target: [_GATE_CMD],
    )
    seen: list[str] = []

    def _agent(**k):
        seen.append(k["failing_summary"])
        return _oos_result()

    monkeypatch.setattr("robotsix_mill.stages.ci_fix.run_ci_fix_agent", _agent)

    t = _fixing_ci(ctx)
    _setup_repo(ctx, t)

    out = CIFixStage().run(t, ctx)
    assert out.next_state is State.IMPLEMENT_COMPLETE
    assert ctx.service.recent_proposals_for(SourceKind.CI_FIX_DEPENDENCY) == []
    assert seen and "introduced by THIS ticket" in seen[0]
    assert _GATE_CMD in seen[0]


def test_out_of_scope_description_records_toolchain_pins(tmp_path, monkeypatch):
    """The spawned dependency ticket records the toolchain version the
    workflow pins, so the fixer formats with the same version as CI."""
    ctx = _gh(tmp_path)
    _oos_forge(monkeypatch, alert_paths=("src/untouched.py",))
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.run_ci_fix_agent",
        lambda **k: _oos_result(),
    )
    t = _fixing_ci(ctx)
    repo_dir = _setup_repo(ctx, t)
    wf = tmp_path / repo_dir / ".github" / "workflows"
    wf.mkdir(parents=True)
    (wf / "ci.yml").write_text(
        "jobs:\n  analyze:\n    steps:\n"
        "      - uses: subosito/flutter-action@abc\n"
        "        with:\n          flutter-version: 3.47.2\n"
    )

    out = CIFixStage().run(t, ctx)
    assert out.next_state is State.BLOCKED
    fix = ctx.service.recent_proposals_for(SourceKind.CI_FIX_DEPENDENCY)[0]
    desc = ctx.service.workspace(fix).read_description()
    assert "CI toolchain pins" in desc
    assert "flutter-version: 3.47.2" in desc


# ---------------------------------------------------------------------------
# Environment-drift OUT_OF_SCOPE: verdict only recorded after the latest
# target-branch CI run for the check is consulted (gh is unauthenticated in
# the sandbox, so the stage must verify via the host-side forge).
# ---------------------------------------------------------------------------


def _env_drift_result(**over):
    kwargs = {
        "status": "OUT_OF_SCOPE",
        "summary": "CI environment drift — not this ticket's diff",
        "out_of_scope_reason": (
            "the CI runner now defaults to Java 25.0.5, incompatible with "
            "Gradle 8.14.3 pinned in "
            "android/gradle/wrapper/gradle-wrapper.properties"
        ),
        "failing_check": "ci / Tests",
        "required_change_area": ".github/workflows/ci.yml (pin a JDK via setup-java)",
    }
    kwargs.update(over)
    return CiFixResult(**kwargs)


def _env_drift_forge(monkeypatch, *, target_conclusion="failure", same_check=True):
    """Wire the forge seams for an env-drift OUT_OF_SCOPE run.

    *check_status* reports a ``ci / Tests`` failure (the PR's failing check);
    ``commit_ci_conclusion`` on the target branch head reports
    *target_conclusion* for that same check when *same_check* is set, so the
    host-side consultation either confirms (``failure``) or refutes
    (``success``) the environment-wide attribution.
    """
    _oos_forge(monkeypatch)
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch, require_checks=False: {
            "conclusion": "failure",
            "failing": [
                {
                    "name": "ci / Tests",
                    "summary": "run",
                    "text": None,
                    "annotations": [],
                }
            ],
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "pr_status",
        lambda self, *, source_branch, require_checks=False: {"sha": "abc123"},
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "list_workflow_runs",
        lambda self, *, branch=None, head_sha=None: [{"head_sha": "mainabc"}],
    )
    failing_names = [{"name": "ci / Tests"}] if same_check else [{"name": "other / X"}]
    monkeypatch.setattr(
        github.GitHubForge,
        "commit_ci_conclusion",
        lambda self, *, sha: {
            "conclusion": target_conclusion,
            "failing": failing_names if target_conclusion == "failure" else [],
            "pending": [],
        },
    )


def test_out_of_scope_env_drift_confirmed_on_target_spawns_and_parks(
    tmp_path, monkeypatch
):
    """Env-drift OUT_OF_SCOPE with the SAME check failing on the target
    branch head records the verdict on evidence and parks on the shared
    dependency-fix ticket (AC2)."""
    ctx = _gh(tmp_path)
    _env_drift_forge(monkeypatch)
    # The pre-agent upstream guard would BLOCK first on the same target
    # failure; bypass it so the env-drift OUT_OF_SCOPE gate is exercised.
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix._check_upstream_ci_breakage",
        lambda *a, **k: None,
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.run_ci_fix_agent",
        lambda **k: _env_drift_result(),
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.git_ops.push_with_lease",
        lambda *a, **k: None,
    )

    t = _fixing_ci(ctx)
    _setup_repo(ctx, t)

    out = CIFixStage().run(t, ctx)
    assert out.next_state is State.BLOCKED

    fixes = ctx.service.recent_proposals_for(SourceKind.CI_FIX_DEPENDENCY)
    assert len(fixes) == 1

    notes = " ".join(e.note or "" for e in ctx.service.history(t.id) if e.note)
    assert "confirmed OUT_OF_SCOPE" in notes
    assert "mainabc" in notes


def test_out_of_scope_env_drift_unconfirmed_on_target_is_suppressed(
    tmp_path, monkeypatch
):
    """Env-drift OUT_OF_SCOPE with the target branch GREEN does NOT record
    the verdict: the failure may be ticket-introduced, so the stage re-polls
    (IMPLEMENT_COMPLETE) instead of parking (AC1)."""
    ctx = _gh(tmp_path)
    _env_drift_forge(monkeypatch, target_conclusion="success")
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.run_ci_fix_agent",
        lambda **k: _env_drift_result(),
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.git_ops.push_with_lease",
        lambda *a, **k: None,
    )

    t = _fixing_ci(ctx)
    _setup_repo(ctx, t)

    out = CIFixStage().run(t, ctx)
    assert out.next_state is State.IMPLEMENT_COMPLETE
    assert "overrode OUT_OF_SCOPE" in (out.note or "")

    assert ctx.service.recent_proposals_for(SourceKind.CI_FIX_DEPENDENCY) == []
    notes = " ".join(e.note or "" for e in ctx.service.history(t.id) if e.note)
    assert "overrode OUT_OF_SCOPE" in notes
    assert "ci / Tests" in notes


# ---------------------------------------------------------------------------
# Green-at-origin/main short-circuit: close instead of parking behind a stale
# fix ticket (ci-fix-out-of-scope-parks-behind-stale-blocked-fix)
# ---------------------------------------------------------------------------


def _target_forge(monkeypatch, *, conclusion="failure", check="CodeQL"):
    """Wire the forge seams for an OUT_OF_SCOPE run plus a consultable
    origin/main HEAD: *check_status* reports the PR's failing *check*, and
    ``commit_ci_conclusion`` on the target-branch head reports *conclusion*
    for it — ``success`` when the fix has already landed on main, ``failure``
    when it is still genuinely red."""
    _oos_forge(monkeypatch, alert_paths=("src/untouched.py",))
    monkeypatch.setattr(
        github.GitHubForge,
        "check_status",
        lambda self, *, source_branch, require_checks=False: {
            "conclusion": "failure",
            "failing": [
                {
                    "name": check,
                    "summary": "alert",
                    "text": None,
                    "annotations": [],
                }
            ],
        },
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "list_workflow_runs",
        lambda self, *, branch=None, head_sha=None: [{"head_sha": "mainabc"}],
    )
    monkeypatch.setattr(
        github.GitHubForge,
        "commit_ci_conclusion",
        lambda self, *, sha: {
            "conclusion": conclusion,
            "failing": [{"name": check}] if conclusion == "failure" else [],
            "pending": [],
        },
    )


def test_out_of_scope_check_green_on_main_closes_no_park(tmp_path, monkeypatch):
    """OUT_OF_SCOPE with the failing check already GREEN at origin/main HEAD
    closes the ticket as no-change instead of parking behind a fix ticket —
    the fix has landed on main, so there is nothing left to wait on."""
    ctx = _gh(tmp_path)
    _target_forge(monkeypatch, conclusion="success")
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.run_ci_fix_agent",
        lambda **k: _oos_result(),
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.git_ops.push_with_lease",
        lambda *a, **k: None,
    )

    t = _fixing_ci(ctx)
    _setup_repo(ctx, t)

    out = CIFixStage().run(t, ctx)
    assert out.next_state is State.DONE
    assert "already green at origin/main HEAD" in (out.note or "")
    # No fix ticket was spawned and the ticket is not parked (no depends_on).
    assert ctx.service.recent_proposals_for(SourceKind.CI_FIX_DEPENDENCY) == []
    assert json.loads(ctx.service.get(t.id).depends_on or "[]") == []


def test_out_of_scope_green_on_main_closes_stale_fix_and_unblocks_chain(
    tmp_path, monkeypatch
):
    """A stale BLOCKED fix ticket for the same fingerprint is closed DONE by
    a later pass that finds the check green at origin/main, so the parked
    chain auto-resumes instead of parking forever behind the stuck anchor."""
    ctx = _gh(tmp_path)
    _target_forge(monkeypatch, conclusion="failure")
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix._check_upstream_ci_breakage",
        lambda *a, **k: None,
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.run_ci_fix_agent",
        lambda **k: _oos_result(),
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.git_ops.push_with_lease",
        lambda *a, **k: None,
    )

    # Pass 1: main still red -> the source ticket parks on a shared fix ticket.
    t1 = _fixing_ci(ctx)
    _setup_repo(ctx, t1)
    out1 = CIFixStage().run(t1, ctx)
    assert out1.next_state is State.BLOCKED
    fixes = ctx.service.recent_proposals_for(SourceKind.CI_FIX_DEPENDENCY)
    assert len(fixes) == 1
    fix = fixes[0]
    assert json.loads(ctx.service.get(fix.id).unblocks or "[]") == [t1.id]

    # The fix ticket is stuck BLOCKED (e.g. implement's 'unverified already
    # fixed' loop) even though main now carries the fix.
    ctx.service.transition(fix.id, State.BLOCKED, note="unverified already fixed")

    # Pass 2: main is green -> the stale fix is closed DONE (auto-unblocking
    # t1) and the second source ticket closes instead of parking/re-driving.
    _target_forge(monkeypatch, conclusion="success")
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.run_ci_fix_agent",
        lambda **k: _oos_result(),
    )
    t2 = _fixing_ci(ctx)
    _setup_repo(ctx, t2)
    out2 = CIFixStage().run(t2, ctx)
    assert out2.next_state is State.DONE
    assert "already green at origin/main HEAD" in (out2.note or "")

    # No new fix spawned; the stale one is DONE and the parked chain resumed.
    fixes = ctx.service.recent_proposals_for(SourceKind.CI_FIX_DEPENDENCY)
    assert len(fixes) == 1
    assert ctx.service.get(fix.id).state is State.DONE
    assert ctx.service.get(t1.id).state is not State.BLOCKED


def test_out_of_scope_target_red_still_parks(tmp_path, monkeypatch):
    """When the failing check is still RED at origin/main HEAD the green
    short-circuit does NOT fire — the ticket parks on the fix ticket as
    before (a genuine environment-wide failure needs the fix)."""
    ctx = _gh(tmp_path)
    _target_forge(monkeypatch, conclusion="failure")
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix._check_upstream_ci_breakage",
        lambda *a, **k: None,
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.run_ci_fix_agent",
        lambda **k: _oos_result(),
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.git_ops.push_with_lease",
        lambda *a, **k: None,
    )

    t = _fixing_ci(ctx)
    _setup_repo(ctx, t)

    out = CIFixStage().run(t, ctx)
    assert out.next_state is State.BLOCKED
    assert len(ctx.service.recent_proposals_for(SourceKind.CI_FIX_DEPENDENCY)) == 1


# ---------------------------------------------------------------------------
# Repeat-OOS suppression: within-ticket cross-cycle memory
# ---------------------------------------------------------------------------


def test_repeat_oos_second_cycle_main_green_closes_without_agent(tmp_path, monkeypatch):
    """Same failure, second cycle, main green -> close without a second agent
    turn.  The memo (recorded on the first cycle) re-routes the repeat into
    the deterministic OOS handling, which re-consults origin/main and closes
    DONE as no-change — the agent is invoked only once across both runs."""
    ctx = _gh(tmp_path)
    _target_forge(monkeypatch, conclusion="failure")
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix._check_upstream_ci_breakage",
        lambda *a, **k: None,
    )
    calls = []

    def _spy(**k):
        calls.append(1)
        return _oos_result()

    monkeypatch.setattr("robotsix_mill.stages.ci_fix.run_ci_fix_agent", _spy)
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.git_ops.push_with_lease",
        lambda *a, **k: None,
    )

    t = _fixing_ci(ctx)
    _setup_repo(ctx, t)

    # First cycle: main still red -> agent diagnoses OUT_OF_SCOPE and parks.
    out1 = CIFixStage().run(t, ctx)
    assert out1.next_state is State.BLOCKED
    assert len(ctx.service.recent_proposals_for(SourceKind.CI_FIX_DEPENDENCY)) == 1
    assert calls == [1]

    # Second cycle on the SAME ticket: main now green.  Memo re-routes into
    # OOS handling -> _close_when_fix_already_on_main closes WITHOUT the agent.
    _target_forge(monkeypatch, conclusion="success")
    out2 = CIFixStage().run(t, ctx)
    assert out2.next_state is State.DONE
    assert "already green at origin/main HEAD" in (out2.note or "")
    assert calls == [1]  # agent invoked exactly once across both runs
    assert len(ctx.service.recent_proposals_for(SourceKind.CI_FIX_DEPENDENCY)) == 1


def test_repeat_oos_second_cycle_main_still_red_reparks_without_agent(
    tmp_path, monkeypatch
):
    """Same failure, second cycle, main still red -> re-park without a second
    agent turn.  The memo re-route goes through resolve_existing_fix label
    dedup, so no sibling fix ticket is spawned and the dependency count stays
    at 1."""
    ctx = _gh(tmp_path)
    _target_forge(monkeypatch, conclusion="failure")
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix._check_upstream_ci_breakage",
        lambda *a, **k: None,
    )
    calls = []

    def _spy(**k):
        calls.append(1)
        return _oos_result()

    monkeypatch.setattr("robotsix_mill.stages.ci_fix.run_ci_fix_agent", _spy)
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.git_ops.push_with_lease",
        lambda *a, **k: None,
    )

    t = _fixing_ci(ctx)
    _setup_repo(ctx, t)

    out1 = CIFixStage().run(t, ctx)
    assert out1.next_state is State.BLOCKED
    assert calls == [1]
    assert len(ctx.service.recent_proposals_for(SourceKind.CI_FIX_DEPENDENCY)) == 1

    out2 = CIFixStage().run(t, ctx)
    assert out2.next_state is State.BLOCKED
    assert calls == [1]  # agent not re-invoked
    # No sibling spawned — the memo re-route re-parks on the existing fix.
    assert len(ctx.service.recent_proposals_for(SourceKind.CI_FIX_DEPENDENCY)) == 1


def test_repeat_oos_different_failure_still_runs_agent(tmp_path, monkeypatch):
    """Different failure (different failing check name) -> memo miss -> the
    agent still runs.  The memo can never suppress a genuinely new failure."""
    ctx = _gh(tmp_path)
    _target_forge(monkeypatch, conclusion="failure", check="CodeQL")
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix._check_upstream_ci_breakage",
        lambda *a, **k: None,
    )
    calls = []

    def _spy(**k):
        calls.append(1)
        return _oos_result()

    monkeypatch.setattr("robotsix_mill.stages.ci_fix.run_ci_fix_agent", _spy)
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.git_ops.push_with_lease",
        lambda *a, **k: None,
    )

    t = _fixing_ci(ctx)
    _setup_repo(ctx, t)

    CIFixStage().run(t, ctx)
    assert calls == [1]

    # Second run with a DIFFERENT failing check name -> a different memo key
    # -> memo miss -> agent invoked again.
    _target_forge(monkeypatch, conclusion="failure", check="Lint")
    out2 = CIFixStage().run(t, ctx)
    assert out2.next_state is State.BLOCKED
    assert len(calls) == 2  # agent invoked again (once per run) on the memo miss


def test_repeat_oos_corrupt_memo_guard_returns_none_agent_runs(tmp_path, monkeypatch):
    """A corrupt ci_fix_oos_seen.json loads as {} and the guard returns None,
    so the agent runs as today (best-effort read, never raised)."""
    ctx = _gh(tmp_path)
    _target_forge(monkeypatch, conclusion="failure")
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix._check_upstream_ci_breakage",
        lambda *a, **k: None,
    )
    calls = []

    def _spy(**k):
        calls.append(1)
        return _oos_result()

    monkeypatch.setattr("robotsix_mill.stages.ci_fix.run_ci_fix_agent", _spy)
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.git_ops.push_with_lease",
        lambda *a, **k: None,
    )

    t = _fixing_ci(ctx)
    _setup_repo(ctx, t)
    # Pre-seed a corrupt memo file.
    artifacts = ctx.service.workspace(t).artifacts_dir
    artifacts.mkdir(parents=True, exist_ok=True)
    (artifacts / "ci_fix_oos_seen.json").write_text("{not json")

    out = CIFixStage().run(t, ctx)
    assert calls == [1]  # guard returned None -> agent ran
    assert out.next_state is State.BLOCKED


def test_oos_seen_key_stable_across_path_line_and_run_noise():
    """Key stability is inherited from _normalize_ci_failure_reason: the same
    failing check with differing path:line / run-id / timestamp noise produces
    the same _oos_seen_key; a different check produces a different key."""
    from robotsix_mill.stages.ci_fix import _oos_seen_key

    failing = [{"name": "Trivy"}]
    s1 = (
        "## ❌ FAILED: Trivy\n\n**Annotations:**\n"
        "- [error] Dockerfile:10: CVE-2026-97044 in libfoo\n"
        "run 1234567890\n2026-12-16T16:19:00Z"
    )
    s2 = (
        "## ❌ FAILED: Trivy\n\n**Annotations:**\n"
        "- [error] Dockerfile:42: CVE-2026-97044 in libfoo\n"
        "run 9999999999\n2026-12-16T16:27:00Z"
    )
    assert _oos_seen_key(failing, s1) == _oos_seen_key(failing, s2)

    other = [{"name": "Lint"}]
    assert _oos_seen_key(other, s1) != _oos_seen_key(failing, s1)


# ---------------------------------------------------------------------------
# Relation guard: unrelated non-code diff -> passive upstream park (no fix ticket)
# ---------------------------------------------------------------------------

# Repo-level code/test-gate failing checks a non-code diff cannot influence.
_RELATION_FAILING = [
    {"name": "Tests", "summary": "run", "text": None, "annotations": []},
    {
        "name": "Dependency audit (SARIF)",
        "summary": "run",
        "text": None,
        "annotations": [],
    },
]
_RELATION_SUMMARY = (
    "## ❌ Tests\n\n## ❌ Dependency audit (SARIF)\n\n**Job logs:**\nlog"
)


def test_relation_guard_blocks_unrelated_diff_no_spawn(tmp_path, monkeypatch):
    """_spawn_or_reuse_fix with an unrelated non-code changed_paths returns
    BLOCKED with a UPSTREAM_CI_BLOCK_MARKER note and does NOT call
    spawn_dependency_fix (no ci_fix_dependency ticket created)."""
    ctx = _gh(tmp_path)
    t = _fixing_ci(ctx)
    _setup_repo(ctx, t)
    # Green-wins path is not green here (proceed to the relation guard).
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.CIFixStage._close_when_fix_already_on_main",
        lambda *a, **k: None,
    )
    spawn_calls = []
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.dependency_fix.spawn_dependency_fix",
        lambda *a, **k: spawn_calls.append(1) or Outcome(State.BLOCKED, "fix"),
    )

    stage = CIFixStage()
    out = stage._spawn_or_reuse_fix(
        t,
        ctx,
        t.branch,
        _oos_result(),
        _RELATION_SUMMARY,
        "abc123",
        [],
        failing=_RELATION_FAILING,
        changed_paths={"Makefile"},
    )
    assert out.next_state is State.BLOCKED
    assert out.note.startswith(UPSTREAM_CI_BLOCK_MARKER)
    assert "Tests" in out.note
    assert "Makefile" in out.note
    # spawn_dependency_fix was never invoked, so no fix ticket was created.
    assert spawn_calls == []
    assert ctx.service.recent_proposals_for(SourceKind.CI_FIX_DEPENDENCY) == []


def test_relation_guard_green_wins_before_guard(tmp_path, monkeypatch):
    """The green path (_close_when_fix_already_on_main returning DONE) runs
    FIRST and returns before the relation guard — no spawn for a Makefile
    edit when main is already green."""
    ctx = _gh(tmp_path)
    t = _fixing_ci(ctx)
    _setup_repo(ctx, t)
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.CIFixStage._close_when_fix_already_on_main",
        lambda *a, **k: Outcome(
            State.DONE, "no change needed — already green at origin/main HEAD"
        ),
    )
    spawn_calls = []
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.dependency_fix.spawn_dependency_fix",
        lambda *a, **k: spawn_calls.append(1) or Outcome(State.BLOCKED, "fix"),
    )

    stage = CIFixStage()
    out = stage._spawn_or_reuse_fix(
        t,
        ctx,
        t.branch,
        _oos_result(),
        _RELATION_SUMMARY,
        "abc123",
        [],
        failing=_RELATION_FAILING,
        changed_paths={"Makefile"},
    )
    assert out.next_state is State.DONE
    assert "already green at origin/main HEAD" in out.note
    assert spawn_calls == []


def test_relation_guard_related_diff_still_spawns(tmp_path, monkeypatch):
    """A related diff (src/**) still reaches spawn_dependency_fix — no
    behavior change for genuinely related diffs."""
    ctx = _gh(tmp_path)
    t = _fixing_ci(ctx)
    _setup_repo(ctx, t)
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.CIFixStage._close_when_fix_already_on_main",
        lambda *a, **k: None,
    )
    spawn_calls = []
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.dependency_fix.spawn_dependency_fix",
        lambda *a, **k: spawn_calls.append(1) or Outcome(State.BLOCKED, "fix"),
    )

    stage = CIFixStage()
    out = stage._spawn_or_reuse_fix(
        t,
        ctx,
        t.branch,
        _oos_result(),
        _RELATION_SUMMARY,
        "abc123",
        [],
        failing=_RELATION_FAILING,
        changed_paths={"src/app.py"},
    )
    assert out.next_state is State.BLOCKED
    assert spawn_calls == [1]


def _fixing_ci_src(ctx, source):
    """Like _fixing_ci but creates the ticket with an explicit *source*."""
    t = ctx.service.create("x", "y", source=source)
    for st in (
        State.READY,
        State.DELIVERABLE,
        State.IMPLEMENT_COMPLETE,
        State.FIXING_CI,
    ):
        ctx.service.transition(t.id, st)
    ctx.service.set_branch(t.id, f"mill/{t.id}")
    return ctx.service.get(t.id)


def test_relation_guard_source_ci_exempt(tmp_path, monkeypatch):
    """A source=ci ticket is exempt from the relation guard (it exists to fix
    the breakage) — it still reaches spawn_dependency_fix even for a
    non-code diff."""
    ctx = _gh(tmp_path)
    t = _fixing_ci_src(ctx, SourceKind.CI)
    _setup_repo(ctx, t)
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.CIFixStage._close_when_fix_already_on_main",
        lambda *a, **k: None,
    )
    spawn_calls = []
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.dependency_fix.spawn_dependency_fix",
        lambda *a, **k: spawn_calls.append(1) or Outcome(State.BLOCKED, "fix"),
    )

    stage = CIFixStage()
    stage._spawn_or_reuse_fix(
        t,
        ctx,
        t.branch,
        _oos_result(),
        _RELATION_SUMMARY,
        "abc123",
        [],
        failing=_RELATION_FAILING,
        changed_paths={"Makefile"},
    )
    assert spawn_calls == [1]


def test_relation_guard_repeat_oos_forwards_changed_paths(tmp_path, monkeypatch):
    """A repeat-OOS memo hit re-routes into _handle_out_of_scope and MUST
    forward changed_paths so the relation guard still fires on the second
    cycle without the agent."""
    ctx = _gh(tmp_path)
    t = _fixing_ci(ctx)
    repo_dir = _setup_repo(ctx, t)
    memo = {
        _oos_seen_key(_RELATION_FAILING, _RELATION_SUMMARY): {
            "summary": "repo debt — not this ticket's diff",
            "out_of_scope_reason": "outside this ticket's diff",
            "failing_check": "Tests",
            "required_change_area": "repo-level",
        }
    }
    _save_oos_seen(ctx, t, memo)

    forwarded = {}
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.CIFixStage._handle_out_of_scope",
        # changed_paths is the final positional arg forwarded by
        # _suppress_repeat_oos.
        lambda *a, **k: (
            forwarded.update(changed_paths=a[-1]) or Outcome(State.BLOCKED, "handled")
        ),
    )

    stage = CIFixStage()
    out = stage._suppress_repeat_oos(
        t,
        ctx,
        _RELATION_FAILING,
        _RELATION_SUMMARY,
        repo_dir,
        t.branch,
        "abc123",
        changed_paths={"Makefile"},
    )
    assert out is not None
    assert forwarded.get("changed_paths") == {"Makefile"}


def test_relation_guard_handle_out_of_scope_forwards_changed_paths(
    tmp_path, monkeypatch
):
    """_handle_out_of_scope forwards changed_paths into _spawn_or_reuse_fix
    (the end-to-end threading from run -> _suppress_repeat_oos ->
    _handle_out_of_scope -> _spawn_or_reuse_fix)."""
    ctx = _gh(tmp_path)
    _oos_forge(monkeypatch, alert_paths=("src/untouched.py",))
    t = _fixing_ci(ctx)
    repo_dir = _setup_repo(ctx, t)
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.CIFixStage._reject_in_scope_alerts",
        lambda *a, **k: None,
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.CIFixStage._refresh_stale_branch_once",
        lambda *a, **k: None,
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.CIFixStage._retry_transient_ci_failure",
        lambda *a, **k: None,
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.CIFixStage._recheck_after_merged_fix",
        lambda *a, **k: None,
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.CIFixStage._verify_env_drift_on_target",
        lambda *a, **k: None,
    )
    forwarded = {}
    monkeypatch.setattr(
        "robotsix_mill.stages.ci_fix.CIFixStage._spawn_or_reuse_fix",
        # changed_paths is the final positional arg forwarded by
        # _handle_out_of_scope.
        lambda *a, **k: (
            forwarded.update(changed_paths=a[-1]) or Outcome(State.BLOCKED, "x")
        ),
    )

    stage = CIFixStage()
    stage._handle_out_of_scope(
        t,
        ctx,
        t.branch,
        _oos_result(),
        _RELATION_SUMMARY,
        "abc123",
        repo_dir,
        _RELATION_FAILING,
        changed_paths={"Makefile"},
    )
    assert forwarded.get("changed_paths") == {"Makefile"}
