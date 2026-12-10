"""Scope-guardrail tests for the implement stage's test-baseline check.

Extracted from ``test_implement_scope_guardrail.py`` as part of a
module-size split so that file stays under the 3000-line action
threshold.

Covers the ``_run_scope_guardrail`` baseline gate: blocking on
pre-existing base-branch test failures, baseline-fix ticket handling,
remote base-sha resolution, pass caching / sha invalidation, sandbox
unavailability and dependency-fix spawning.
"""

import json
from pathlib import Path

import pytest

from robotsix_mill.agents import coding
from robotsix_mill.core.states import State
from robotsix_mill.scm.vcs import git_ops
from robotsix_mill.stages.implement import ImplementStage
from tests.stages.implement.conftest import (
    _fake_agent,
    _ticket,
    _write_file_map,
    make_bare_repo,
)

# --- test-baseline check -------------------------------------------------


def test_baseline_check_blocks_on_failure(ctx_factory, tmp_path, monkeypatch):
    """AC1: pre-existing base-branch test failures block before the loop."""
    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(
        forge_remote_url=remote,
        test_command="true",
        review_enabled="false",
    )

    agent_called = []

    def _fake_agent_run(*a, **kw):
        agent_called.append(1)
        return ("done", [], "", None, None, False, "")

    monkeypatch.setattr(coding, "run_implement_agent", _fake_agent_run)

    # Force the baseline check to fail.
    def _failing_test_agent(
        *, settings, repo_dir, repo_config=None, retry_on_failure=False
    ):
        return False, "tests failed (rc=1); pre-existing failure"

    monkeypatch.setattr(
        "robotsix_mill.stages.implement.run_test_agent", _failing_test_agent
    )

    t = _ticket(ctx)
    _write_file_map(ctx, t, "feature.txt")

    out = ImplementStage().run(t, ctx)

    assert out.next_state is State.BLOCKED
    assert "pre-existing test failures" in out.note
    assert "main" in out.note  # forge_target_branch
    # The agent loop must never be entered.
    assert len(agent_called) == 0

    # implement.md artifact must exist.
    artifacts = ctx.service.workspace(t).artifacts_dir
    assert (artifacts / "implement.md").exists()
    content = (artifacts / "implement.md").read_text(encoding="utf-8")
    assert "BLOCKED" in content


def test_baseline_check_skipped_for_baseline_fix_ticket(
    ctx_factory, tmp_path, monkeypatch
):
    """Regression: a baseline-fix ticket (source=IMPLEMENT_BASELINE_DEPENDENCY)
    must NOT re-run the baseline gate.

    Such a ticket exists to repair the red base, so it has to implement
    AGAINST that still-red base. Re-running the gate on it would spawn yet
    another baseline fix, which dedups to the ticket itself
    ("Ticket cannot depend on itself" -> Fatal), deadlocking the ticket and
    every ticket parked behind it (board-wide deadlock).
    """
    from robotsix_mill.core.models import SourceKind

    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(
        forge_remote_url=remote,
        test_command="true",
        review_enabled="false",
    )

    # Spy: the baseline gate must never be entered for this source. If the
    # guard regresses, this records a call and the assertion below fails.
    baseline_calls: list[int] = []
    monkeypatch.setattr(
        ImplementStage,
        "_run_baseline_check",
        staticmethod(lambda *a, **kw: baseline_calls.append(1)),
    )

    agent_called: list[int] = []

    def _fake_agent_run(*, settings, repo_dir, **_kwargs):
        del settings
        agent_called.append(1)
        (Path(repo_dir) / "feature.txt").write_text("done")
        return ("done", ["feature.txt"], "", None, None, False, "")

    monkeypatch.setattr(coding, "run_implement_agent", _fake_agent_run)

    t = ctx.service.create(
        "baseline: pre-existing test failures — main abc1234",
        "Repair the red base.",
        source=SourceKind.IMPLEMENT_BASELINE_DEPENDENCY,
    )
    ctx.service.transition(t.id, State.READY)
    t = ctx.service.get(t.id)
    _write_file_map(ctx, t, "feature.txt")

    out = ImplementStage().run(t, ctx)

    # The baseline gate was skipped for the baseline-fix ticket ...
    assert baseline_calls == []
    # ... and the implement loop ran normally against the (red) base.
    assert len(agent_called) == 1
    assert out.next_state is State.DOCUMENTING


def test_baseline_checks_out_remote_base_sha_not_local_branch(
    ctx_factory, tmp_path, monkeypatch
):
    """Regression: the baseline must check out the EXACT origin/<branch>
    commit (base_sha), not the clone's possibly-stale local branch ref.

    The old `checkout(repo, "main")` ran whatever the local main pointed at
    — often stale — while labelling the result with the fresh remote SHA, so
    a fix that already landed on main was reported as still-failing and
    poisoned the gate. Assert the baseline checks out a 40-hex SHA.
    """
    from robotsix_mill.scm.vcs import git_ops

    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(
        forge_remote_url=remote, test_command="true", review_enabled="false"
    )

    calls: list[str] = []
    real_checkout = git_ops.checkout

    def _spy(repo, name):
        calls.append(name)
        real_checkout(repo, name)

    monkeypatch.setattr(git_ops, "checkout", _spy)
    # Fail the baseline so the run stops right after it (no real branch ops).
    monkeypatch.setattr(
        "robotsix_mill.stages.implement.run_test_agent",
        lambda **kw: (False, "pre-existing"),
    )
    monkeypatch.setattr(
        coding,
        "run_implement_agent",
        lambda *a, **kw: ("done", [], "", None, None, False, ""),
    )

    t = _ticket(ctx)
    _write_file_map(ctx, t, "feature.txt")
    out = ImplementStage().run(t, ctx)

    assert out.next_state is State.BLOCKED
    # A full SHA was checked out for the baseline — not the bare branch name.
    assert any(
        len(c) == 40 and all(ch in "0123456789abcdef" for ch in c) for c in calls
    ), calls


def test_baseline_check_proceeds_on_pass(ctx_factory, tmp_path, monkeypatch):
    """AC2: passing baseline → loop proceeds normally."""
    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(
        forge_remote_url=remote,
        test_command="true",
        review_enabled="false",
    )

    agent_called = []

    def _fake_agent_run(
        *,
        settings,
        repo_dir,
        spec,
        feedback=None,
        reference_files=None,
        message_history=None,
        memory="",
        epic_workspace_path=None,
        previous_attempt_summary=None,
        **_kwargs,
    ):
        del (
            settings,
            spec,
            feedback,
            reference_files,
            message_history,
            memory,
            epic_workspace_path,
            previous_attempt_summary,
        )
        agent_called.append(1)
        (Path(repo_dir) / "feature.txt").write_text("done")
        return ("done", ["feature.txt"], "", None, None, False, "")

    monkeypatch.setattr(coding, "run_implement_agent", _fake_agent_run)

    # Baseline check passes via fake_sandbox (test_command="true" → rc=0).
    t = _ticket(ctx)
    _write_file_map(ctx, t, "feature.txt")

    out = ImplementStage().run(t, ctx)

    assert out.next_state is State.DOCUMENTING
    assert len(agent_called) == 1


def test_baseline_check_no_test_command(ctx_factory, tmp_path, monkeypatch):
    """AC3: no test_command → baseline passes trivially → loop proceeds."""
    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(
        forge_remote_url=remote,
        test_command="",  # empty → run_test_agent returns (True, ...)
        review_enabled="false",
    )

    agent_called = []

    def _fake_agent_run(
        *,
        settings,
        repo_dir,
        spec,
        feedback=None,
        reference_files=None,
        message_history=None,
        memory="",
        epic_workspace_path=None,
        previous_attempt_summary=None,
        **_kwargs,
    ):
        del (
            settings,
            spec,
            feedback,
            reference_files,
            message_history,
            memory,
            epic_workspace_path,
            previous_attempt_summary,
        )
        agent_called.append(1)
        (Path(repo_dir) / "feature.txt").write_text("done")
        return ("done", ["feature.txt"], "", None, None, False, "")

    monkeypatch.setattr(coding, "run_implement_agent", _fake_agent_run)

    t = _ticket(ctx)
    _write_file_map(ctx, t, "feature.txt")

    out = ImplementStage().run(t, ctx)

    assert out.next_state is State.DOCUMENTING
    assert len(agent_called) == 1

    # Cache must exist with passed=true.
    cache_path = ctx.service.workspace(t).artifacts_dir / "baseline_check.json"
    assert cache_path.exists()
    cache = json.loads(cache_path.read_text(encoding="utf-8"))
    assert cache["passed"] is True
    assert "no test gate configured" in cache["diagnosis"]


def test_baseline_check_cached_on_retry(ctx_factory, tmp_path, monkeypatch):
    """AC4: cached baseline failure is reused on retry — no re-execution."""
    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(
        forge_remote_url=remote,
        test_command="true",
        review_enabled="false",
    )

    call_count = [0]

    def _counted_test_agent(
        *, settings, repo_dir, repo_config=None, retry_on_failure=False
    ):
        call_count[0] += 1
        return False, "pre-existing failure"

    monkeypatch.setattr(
        "robotsix_mill.stages.implement.run_test_agent", _counted_test_agent
    )
    monkeypatch.setattr(coding, "run_implement_agent", _fake_agent(None))

    t = _ticket(ctx)

    # First run: baseline check runs, blocks.
    out1 = ImplementStage().run(t, ctx)
    assert out1.next_state is State.BLOCKED
    assert call_count[0] == 1

    # Second run (resume): cache hit, no re-execution.
    # The ticket is still BLOCKED; we simulate a resume by re-running
    # (the stage calls _clone_and_branch which will do a fresh clone,
    # but the cache is still on disk from the first run).
    out2 = ImplementStage().run(t, ctx)
    assert out2.next_state is State.BLOCKED
    assert call_count[0] == 1  # still 1 — no second invocation


def test_baseline_check_sha_invalidation(ctx_factory, tmp_path, monkeypatch):
    """AC5: cached failure with old SHA → re-runs when base advances."""
    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(
        forge_remote_url=remote,
        test_command="true",
        review_enabled="false",
    )

    call_count = [0]
    # First call fails, second call passes (simulating operator fix).
    results = [(False, "old failure"), (True, "all passed")]

    def _counted_test_agent(
        *, settings, repo_dir, repo_config=None, retry_on_failure=False
    ):
        idx = min(call_count[0], len(results) - 1)
        passed, diag = results[idx]
        call_count[0] += 1
        return passed, diag

    monkeypatch.setattr(
        "robotsix_mill.stages.implement.run_test_agent", _counted_test_agent
    )

    t = _ticket(ctx)

    # First run: baseline check fails, caches result.
    out1 = ImplementStage().run(t, ctx)
    assert out1.next_state is State.BLOCKED
    assert call_count[0] == 1

    # Tamper with the cache: change the base_sha so it no longer
    # matches the current remote SHA.  This simulates the base
    # branch advancing.
    cache_path = ctx.service.workspace(t).artifacts_dir / "baseline_check.json"
    cache = json.loads(cache_path.read_text(encoding="utf-8"))
    cache["base_sha"] = "0000000000000000000000000000000000000000"
    cache_path.write_text(json.dumps(cache), encoding="utf-8")

    # Now re-run: cache SHA mismatch → re-execute.
    # Also need to bypass the agent since this time the test passes.
    monkeypatch.setattr(
        coding,
        "run_implement_agent",
        _fake_agent({"feature.txt": "done"}),
    )

    out2 = ImplementStage().run(t, ctx)
    # The second call to _counted_test_agent returned (True, ...) → proceed.
    assert out2.next_state is State.DOCUMENTING
    # Baseline re-executed (call 2); per-iteration test gate may add more.
    assert call_count[0] >= 2  # re-executed

    # Cache updated with new result.
    cache2 = json.loads(cache_path.read_text(encoding="utf-8"))
    assert cache2["passed"] is True


def test_baseline_check_sandbox_unavailable(ctx_factory, tmp_path, monkeypatch):
    """AC6: sandbox unavailable during baseline check → transient SandboxError.

    A sandbox that fails to launch is infrastructure, not a pre-existing
    failure on the base: it must raise a transient error (worker retries
    with backoff) rather than caching a bogus baseline failure, blocking the
    ticket, and spawning a phantom baseline-fix.
    """
    from robotsix_mill.runtime.transient_errors import classify_stage_error
    from robotsix_mill.sandbox import SandboxError

    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(
        forge_remote_url=remote,
        test_command="true",
        review_enabled="false",
    )

    def _sandbox_error(*, settings, repo_dir, repo_config=None, retry_on_failure=False):
        return False, "sandbox unavailable: Docker daemon not running"

    monkeypatch.setattr("robotsix_mill.stages.implement.run_test_agent", _sandbox_error)

    t = _ticket(ctx)

    with pytest.raises(SandboxError) as excinfo:
        ImplementStage().run(t, ctx)
    assert "sandbox unavailable" in str(excinfo.value)
    assert classify_stage_error(excinfo.value) == "transient"

    # No bogus "passed: False" baseline cache — a retry re-attempts cleanly.
    cache_path = ctx.service.workspace(t).artifacts_dir / "baseline_check.json"
    assert not cache_path.exists()


def test_baseline_gate_proceeds_when_dependency_fix_done(
    ctx_factory, tmp_path, monkeypatch
):
    """Idempotency: a ticket whose baseline-fix dependency has reached DONE
    for THIS base_sha must NOT re-spawn a duplicate fix — it proceeds.

    Without the guard, on re-entry origin/main is unchanged (the fix lives on
    its own unmerged branch) → same base_sha → cached/fresh FAILING result →
    a brand-new baseline-fix is spawned (the prior DONE one is invisible to
    the open-only dedup), wedging the ticket in an operator-only re-spawn
    cycle.
    """
    from robotsix_mill.core.models import SourceKind

    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(
        forge_remote_url=remote,
        test_command="true",
        review_enabled="false",
    )

    # Force a deterministic resolved base SHA so the title is predictable.
    base_sha = "a1b2c3d4" + "0" * 32
    monkeypatch.setattr(git_ops, "remote_branch_sha", lambda *a, **kw: base_sha)
    # The baseline test agent reports FAILING — without the guard this would
    # re-spawn a fix.
    monkeypatch.setattr(
        "robotsix_mill.stages.implement.run_test_agent",
        lambda **kw: (False, "pre-existing failure"),
    )

    fix_title = ImplementStage._baseline_fix_title(
        ctx.settings, base_sha, ctx.settings.forge_target_branch
    )
    fix = ctx.service.create(
        fix_title,
        "Repair the red base.",
        source=SourceKind.IMPLEMENT_BASELINE_DEPENDENCY,
    )
    ctx.service.transition(fix.id, State.DONE)

    t = ctx.service.create("Add feature", "Please add feature.txt")
    ctx.service.set_depends_on(t.id, [fix.id])
    ctx.service.transition(t.id, State.READY)
    t = ctx.service.get(t.id)

    before = len(
        ctx.service.recent_proposals_for(SourceKind.IMPLEMENT_BASELINE_DEPENDENCY)
    )

    out = ImplementStage._run_baseline_check(
        ctx, t, tmp_path, f"mill/{t.id}", False, ctx.settings
    )

    # Proceeds (no short-circuit Outcome) ...
    assert out is None
    # ... and no NEW baseline-fix ticket was spawned.
    after = len(
        ctx.service.recent_proposals_for(SourceKind.IMPLEMENT_BASELINE_DEPENDENCY)
    )
    assert after == before


def test_baseline_gate_spawns_when_dependency_fix_for_different_sha(
    ctx_factory, tmp_path, monkeypatch
):
    """The guard must NOT fire when the depended-on baseline-fix is for a
    DIFFERENT base_sha (different title) — normal gating still spawns/parks.
    """
    from robotsix_mill.core.models import SourceKind

    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(
        forge_remote_url=remote,
        test_command="true",
        review_enabled="false",
    )

    monkeypatch.setattr(
        "robotsix_mill.stages.implement.run_test_agent",
        lambda **kw: (False, "pre-existing failure"),
    )
    monkeypatch.setattr(
        coding,
        "run_implement_agent",
        lambda *a, **kw: ("done", [], "", None, None, False, ""),
    )

    # A DONE baseline-fix for an unrelated base_sha — its title differs from
    # the title computed for the real base, so the guard does not fire.
    other_sha = "deadbeef" + "0" * 32
    fix = ctx.service.create(
        ImplementStage._baseline_fix_title(
            ctx.settings, other_sha, ctx.settings.forge_target_branch
        ),
        "Repair some other red base.",
        source=SourceKind.IMPLEMENT_BASELINE_DEPENDENCY,
    )
    ctx.service.transition(fix.id, State.DONE)

    t = ctx.service.create("Add feature", "Please add feature.txt")
    ctx.service.set_depends_on(t.id, [fix.id])
    ctx.service.transition(t.id, State.READY)
    t = ctx.service.get(t.id)
    _write_file_map(ctx, t, "feature.txt")

    before = len(
        ctx.service.recent_proposals_for(SourceKind.IMPLEMENT_BASELINE_DEPENDENCY)
    )

    out = ImplementStage().run(t, ctx)

    # Normal gating: pre-existing failure parks the ticket BLOCKED ...
    assert out.next_state is State.BLOCKED
    assert "pre-existing test failures" in out.note
    # ... and a NEW baseline-fix was spawned (guard did not suppress it).
    after = len(
        ctx.service.recent_proposals_for(SourceKind.IMPLEMENT_BASELINE_DEPENDENCY)
    )
    assert after == before + 1
