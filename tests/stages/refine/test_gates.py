"""Unit tests for the RefineGatesMixin gate staticmethods.

Coverage: the five pre-refine gate methods of
:class:`robotsix_mill.stages.refine.gates.RefineGatesMixin` exercised in
isolation — ``_run_dedup_guard``, ``_is_valid_dedup_target``,
``_run_inflight_advisory``, ``_run_freshness_gate`` and
``_run_obsolescence_gate``.  Every method is a ``@staticmethod`` so each
test calls it directly on :class:`RefineStage` (no instance, no full
``RefineStage().run(...)`` pipeline).

Only the LLM collaborators are mocked (the dedup / freshness /
obsolescence agents, the in-flight overlap helpers and the
branch-merged verification facade).  The ``TicketService`` and
``Workspace`` are always real (per-test SQLite on ``tmp_path``).
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

import robotsix_mill.agents.dedup as agents_dedup
import robotsix_mill.agents.freshness as freshness_mod
import robotsix_mill.agents.obsolescence as obsolescence_mod
import robotsix_mill.core.dedup as dedup_top
import robotsix_mill.stages.refine as refine_module
from robotsix_mill.core import db
from robotsix_mill.core.models import SourceKind, TicketKind
from robotsix_mill.core.service import TicketService
from robotsix_mill.core.states import State
from robotsix_mill.stages import StageContext
from robotsix_mill.stages.base import Outcome
from robotsix_mill.stages.refine import RefineStage
from robotsix_mill.stages.refine.helpers import (
    DEDUP_ALREADY_DONE_PREFIX,
    DEDUP_DUPLICATE_PREFIX,
    FRESHNESS_STALE_PREFIX,
    OBSOLESCENCE_GAP_PREFIX,
)

# ---------------------------------------------------------------------------
# fixtures / helpers (minimal copies of the test_refine_stage.py versions)
# ---------------------------------------------------------------------------


@pytest.fixture
def ctx_factory(tmp_path, fake_sandbox):
    from robotsix_mill.config import Settings

    counter = [0]

    def make(**env):
        db.reset_engine()
        s = Settings(data_dir=str(tmp_path / f"data{counter[0]}"), **env)
        db.init_db(s, board_id="test-board")
        svc = TicketService(s, board_id="test-board")
        counter[0] += 1
        from robotsix_mill.config import RepoConfig

        return StageContext(
            settings=s,
            service=svc,
            repo_config=RepoConfig(
                repo_id="test-repo",
                board_id="test-board",
                langfuse_project_name="test",
                langfuse_public_key="pk-test",
                langfuse_secret_key="sk-test",
            ),
        )

    yield make
    db.reset_engine()


# A body comfortably above the 100-char trivial-draft threshold so the
# dedup pipeline runs.  Shares "login"/"form"/"fix" tokens so a
# similarly-worded candidate produces real token overlap.
_DEDUP_DRAFT = (
    "Fix the login form so the user can authenticate. This draft body is "
    "padded well past the hundred character trivial-draft threshold so the "
    "dedup guard actually runs against this ticket."
)


def _ticket(ctx, title="Fix login form", body=None, **kw):
    """Create a DRAFT ticket with a substantive (>100 char) body."""
    if body is None:
        body = _DEDUP_DRAFT
    return ctx.service.create(title, body, **kw)


def _mock_dedup(**verdict):
    def _run(
        *, settings, draft_title, draft_body, candidates_json, repo_dir=None, **kw
    ):
        del settings, draft_title, draft_body, candidates_json, repo_dir, kw
        return verdict

    return _run


# ===========================================================================
# 1. _run_dedup_guard
# ===========================================================================


def test_dedup_guard_trivial_draft_returns_none(ctx_factory, monkeypatch):
    ctx = ctx_factory()
    t = _ticket(ctx)

    calls: list = []

    def _spy(**kw):
        calls.append(kw)
        return {"duplicate_of": "x", "already_done": None, "reason": "dup"}

    monkeypatch.setattr(agents_dedup, "run_dedup_check", _spy)

    out = RefineStage._run_dedup_guard(ctx, t, "short draft", None, ctx.settings)

    assert out is None
    assert calls == []


def test_dedup_guard_skipped_after_operator_sendback(ctx_factory, monkeypatch):
    ctx = ctx_factory()
    t = _ticket(ctx)
    # A candidate sharing tokens so the zero-overlap short-circuit would
    # not otherwise fire.
    _ticket(ctx, title="Login form fix", body="Fix the login form")

    # Operator sendback: DRAFT -> HUMAN_ISSUE_APPROVAL -> request_changes.
    ctx.service.transition(t.id, State.HUMAN_ISSUE_APPROVAL)
    ctx.service.request_changes(t.id, "use awaiting-action columns")
    t = ctx.service.get(t.id)

    calls: list = []

    def _spy(**kw):
        calls.append(kw)
        return {"duplicate_of": "ticket-abc", "already_done": None, "reason": "dup"}

    monkeypatch.setattr(agents_dedup, "run_dedup_check", _spy)

    out = RefineStage._run_dedup_guard(ctx, t, _DEDUP_DRAFT, None, ctx.settings)

    assert out is None
    assert calls == []


def test_dedup_guard_duplicate_verdict_routes_to_done(ctx_factory, monkeypatch):
    ctx = ctx_factory()
    t = _ticket(ctx)
    _ticket(ctx, title="Login form fix", body="Fix the login form")

    monkeypatch.setattr(
        agents_dedup,
        "run_dedup_check",
        _mock_dedup(duplicate_of="ticket-abc", already_done=None, reason="same idea"),
    )

    out = RefineStage._run_dedup_guard(ctx, t, _DEDUP_DRAFT, None, ctx.settings)

    assert out is not None
    assert out.next_state is State.DONE
    assert out.note.startswith(DEDUP_DUPLICATE_PREFIX)


def test_dedup_guard_already_done_verdict_routes_to_done(ctx_factory, monkeypatch):
    ctx = ctx_factory()
    t = _ticket(ctx)
    _ticket(ctx, title="Login form fix", body="Fix the login form")

    monkeypatch.setattr(
        agents_dedup,
        "run_dedup_check",
        _mock_dedup(duplicate_of=None, already_done="abc123", reason="commit found"),
    )

    out = RefineStage._run_dedup_guard(ctx, t, _DEDUP_DRAFT, None, ctx.settings)

    assert out is not None
    assert out.next_state is State.DONE
    assert out.note.startswith(DEDUP_ALREADY_DONE_PREFIX)


def test_dedup_guard_invalid_target_proceeds(ctx_factory, monkeypatch):
    ctx = ctx_factory()
    t = _ticket(ctx)
    # The named target is an un-refined DRAFT candidate (invalid target),
    # which also supplies the token overlap so the LLM runs.
    cand = _ticket(ctx, title="Login form fix", body="Fix the login form")

    monkeypatch.setattr(
        agents_dedup,
        "run_dedup_check",
        _mock_dedup(duplicate_of=cand.id, already_done=None, reason="same idea"),
    )

    out = RefineStage._run_dedup_guard(ctx, t, _DEDUP_DRAFT, None, ctx.settings)

    assert out is None


def test_dedup_guard_no_overlap_skips_llm(ctx_factory, monkeypatch):
    # dedup_skip_on_no_overlap defaults to True; with no candidates the
    # LLM call is skipped entirely.
    ctx = ctx_factory(dedup_skip_on_no_overlap=True)
    t = _ticket(ctx)

    calls: list = []

    def _spy(**kw):
        calls.append(kw)
        return {"duplicate_of": "x", "already_done": None, "reason": "dup"}

    monkeypatch.setattr(agents_dedup, "run_dedup_check", _spy)

    out = RefineStage._run_dedup_guard(ctx, t, _DEDUP_DRAFT, None, ctx.settings)

    assert out is None
    assert calls == []


def test_dedup_guard_check_raises_is_swallowed(ctx_factory, monkeypatch):
    ctx = ctx_factory()
    t = _ticket(ctx)
    _ticket(ctx, title="Login form fix", body="Fix the login form")

    def _boom(**kw):
        raise RuntimeError("dedup boom")

    monkeypatch.setattr(agents_dedup, "run_dedup_check", _boom)

    out = RefineStage._run_dedup_guard(ctx, t, _DEDUP_DRAFT, None, ctx.settings)

    assert out is None


# ===========================================================================
# 1b. deterministic dedup-close protocol
# ===========================================================================


def _refined_candidate(ctx, title, body=None, **kw):
    """Create a candidate that passes ``_is_valid_dedup_target``: drive it
    out of the un-refined DRAFT state (refine progress) and leave it in
    the state the caller then transitions it into."""
    cand = _ticket(ctx, title=title, body=body, **kw)
    ctx.service.transition(cand.id, State.READY, note="refined")
    return cand


def test_dedup_protocol_healthy_candidate_plain_close(ctx_factory):
    from robotsix_mill.stages.refine._gates_dedup import _dedup_close_protocol

    ctx = ctx_factory()
    t = _ticket(ctx)
    cand = _refined_candidate(ctx, "Login form fix")
    body_before = ctx.service.workspace(cand).read_description()

    out = _dedup_close_protocol(ctx, t, cand.id, "same idea", _DEDUP_DRAFT)

    # Healthy actionable candidate fully covering the draft → plain close,
    # no delta port, no state change on the candidate.
    assert out is not None
    assert out.next_state is State.DONE
    assert out.note.startswith(DEDUP_DUPLICATE_PREFIX)
    assert cand.id in out.note
    assert ctx.service.workspace(cand).read_description() == body_before
    assert ctx.service.get(cand.id).state is State.READY


def test_dedup_protocol_absent_requirement_ports_delta_and_closes(ctx_factory):
    """A healthy candidate whose spec misses a path the draft names is not
    a plain close: the delta is ported into the candidate first."""
    from robotsix_mill.stages.refine._gates_dedup import _dedup_close_protocol

    ctx = ctx_factory()
    t = _ticket(ctx, title="Coverage floor migration")
    cand = _ticket(
        ctx,
        title="CI cleanup",
        body=(
            "## Scope\n"
            "- migrate `.github/workflows/ci.yml` to the python-ci reusable\n"
            "## Acceptance criteria\n"
            "- cov-package / run-vulture / check-lock / audit-sarif\n"
        ),
    )
    ctx.service.transition(cand.id, State.READY, note="refined")
    draft = (
        "Migrate the test job to the shared python-ci reusable and add the "
        "80% coverage floor for `.github/workflows/ci.yml` plus "
        "`pyproject.toml`."
    )

    out = _dedup_close_protocol(ctx, t, cand.id, "same work", draft)

    assert out is not None
    assert out.next_state is State.DONE
    assert cand.id in out.note
    # Delta ported with provenance; candidate stays actionable.
    new_body = ctx.service.workspace(cand).read_description()
    assert "pyproject.toml" in new_body
    assert "Dedup-merged delta" in new_body
    assert t.id in new_body
    assert ctx.service.get(cand.id).state is State.READY


def test_dedup_protocol_blocked_resumable_ports_delta_and_resumes(ctx_factory):
    """A resumable-blocked candidate: port the delta, re-queue it, and only
    then close the incoming ticket pointing at the updated candidate."""
    from robotsix_mill.stages.refine._gates_dedup import _dedup_close_protocol

    ctx = ctx_factory()
    t = _ticket(ctx)
    cand = _refined_candidate(ctx, "Login form fix")
    ctx.service.transition(
        cand.id, State.BLOCKED, note="agent error — resumable, retry"
    )
    assert ctx.service.get(cand.id).state is State.BLOCKED

    out = _dedup_close_protocol(ctx, t, cand.id, "same idea", _DEDUP_DRAFT)

    assert out is not None
    assert out.next_state is State.DONE
    assert cand.id in out.note
    assert out.note.endswith("delta merged into candidate")
    # Candidate re-queued back to its blocked-from state (READY).
    assert ctx.service.get(cand.id).state is State.READY
    # Delta ported.
    assert "Dedup-merged delta" in ctx.service.workspace(cand).read_description()


def test_dedup_protocol_blocked_hard_exclude_keeps_incoming_open(ctx_factory):
    """A repo-setting-blocked candidate cannot be re-queued by the
    pipeline: keep the incoming ticket open as the actionable owner and
    mark the older candidate superseded (the evidence scenario)."""
    from robotsix_mill.stages.refine._gates_dedup import _dedup_close_protocol

    ctx = ctx_factory()
    t = _ticket(ctx)
    cand = _refined_candidate(ctx, "Login form fix")
    ctx.service.transition(
        cand.id,
        State.BLOCKED,
        note=(
            "implementation incomplete — repo setting required: enable "
            "branch-protection 'Tests' context"
        ),
        block_reason="repo-setting",
    )

    out = _dedup_close_protocol(ctx, t, cand.id, "same idea", _DEDUP_DRAFT)

    assert out is None  # incoming stays open — refine proceeds
    cand_after = ctx.service.get(cand.id)
    assert cand_after.state is State.BLOCKED  # NOT resumed
    body = ctx.service.workspace(cand_after).read_description()
    assert "Superseded" in body  # marked superseded on the board
    notes = " ".join((ev.note or "") for ev in ctx.service.history(cand_after.id))
    assert "superseded by" in notes


@pytest.mark.parametrize(
    "state", [State.AWAITING_USER_REPLY, State.HUMAN_ISSUE_APPROVAL]
)
def test_dedup_protocol_non_actionable_state_keeps_incoming_open(ctx_factory, state):
    """A candidate waiting on a human (reply / approval) has no
    implementation path: keep the incoming ticket open and supersede it."""
    from robotsix_mill.stages.refine._gates_dedup import _dedup_close_protocol

    ctx = ctx_factory()
    t = _ticket(ctx)
    cand = _ticket(ctx, title="Login form fix")
    ctx.service.transition(cand.id, state)

    out = _dedup_close_protocol(ctx, t, cand.id, "same idea", _DEDUP_DRAFT)

    assert out is None
    cand_after = ctx.service.get(cand.id)
    assert cand_after.state is state
    assert "Superseded" in ctx.service.workspace(cand_after).read_description()


def test_dedup_guard_blocked_hard_excluded_candidate_keeps_incoming_open(
    ctx_factory, monkeypatch
):
    """End-to-end through _run_dedup_guard: a duplicate verdict onto a
    repo-setting-blocked candidate must NOT close the incoming ticket."""
    ctx = ctx_factory()
    t = _ticket(ctx)
    cand = _refined_candidate(ctx, "Login form fix")
    ctx.service.transition(
        cand.id,
        State.BLOCKED,
        note="repo setting required: update 'Tests' required-status context",
        block_reason="repo-setting",
    )

    monkeypatch.setattr(
        agents_dedup,
        "run_dedup_check",
        _mock_dedup(duplicate_of=cand.id, already_done=None, reason="same idea"),
    )

    out = RefineStage._run_dedup_guard(ctx, t, _DEDUP_DRAFT, None, ctx.settings)

    assert out is None  # incoming ticket stays open — refine proceeds
    cand_after = ctx.service.get(cand.id)
    assert cand_after.state is State.BLOCKED
    assert "Superseded" in ctx.service.workspace(cand_after).read_description()


def test_dedup_guard_blocked_resumable_candidate_ports_and_resumes(
    ctx_factory, monkeypatch
):
    """End-to-end through _run_dedup_guard: closing onto a resumable
    blocked candidate ports the delta and re-queues the candidate."""
    ctx = ctx_factory()
    t = _ticket(ctx)
    cand = _refined_candidate(ctx, "Login form fix")
    ctx.service.transition(cand.id, State.BLOCKED, note="agent error — resumable")

    monkeypatch.setattr(
        agents_dedup,
        "run_dedup_check",
        _mock_dedup(duplicate_of=cand.id, already_done=None, reason="same idea"),
    )

    out = RefineStage._run_dedup_guard(ctx, t, _DEDUP_DRAFT, None, ctx.settings)

    assert out is not None
    assert out.next_state is State.DONE
    assert cand.id in out.note
    assert ctx.service.get(cand.id).state is State.READY  # re-queued
    assert "Dedup-merged delta" in ctx.service.workspace(cand).read_description()


# ===========================================================================
# 2. _is_valid_dedup_target
# ===========================================================================


def test_valid_target_unknown_candidate_is_true(ctx_factory):
    ctx = ctx_factory()
    t = _ticket(ctx)

    # A commit-hash-like id that does not resolve to a ticket.
    assert RefineStage._is_valid_dedup_target(ctx, t, "a1b2c3d4e5f6", None) is True


def test_valid_target_circular_is_false(ctx_factory):
    ctx = ctx_factory()
    t = _ticket(ctx)
    cand = _ticket(ctx, title="Other ticket")
    # Candidate was itself closed as a dedup of the current ticket.
    ctx.service.transition(
        cand.id, State.DONE, note=f"{DEDUP_DUPLICATE_PREFIX}{t.id}: circular"
    )

    assert RefineStage._is_valid_dedup_target(ctx, t, cand.id, None) is False


def test_valid_target_errored_candidate_is_false(ctx_factory):
    ctx = ctx_factory()
    t = _ticket(ctx)
    cand = _ticket(ctx, title="Failed attempt")
    ctx.service.transition(cand.id, State.ERRORED)

    assert RefineStage._is_valid_dedup_target(ctx, t, cand.id, None) is False


def test_valid_target_unrefined_draft_is_false(ctx_factory):
    ctx = ctx_factory()
    t = _ticket(ctx)
    # Candidate never progressed past DRAFT (no refine-progress history).
    cand = _ticket(ctx, title="Never refined")

    assert RefineStage._is_valid_dedup_target(ctx, t, cand.id, None) is False


def test_valid_target_sibling_same_parent_is_true(ctx_factory, monkeypatch):
    """When current ticket and candidate share the same parent_id, the
    sibling bypass returns True even if the candidate's branch is unmerged."""
    ctx = ctx_factory()
    parent = _ticket(ctx, title="Parent epic", body="Parent work")
    t = _ticket(ctx, title="Consumer migration for: Foo", parent_id=parent.id)
    cand = _ticket(ctx, title="Consumer migration for: Foo", parent_id=parent.id)
    ctx.service.set_branch(cand.id, "feature/work")
    ctx.service.transition(cand.id, State.DONE, note="implemented the thing")
    cand = ctx.service.get(cand.id)

    # Even with an unmerged branch, the sibling bypass applies.
    monkeypatch.setattr(
        refine_module, "_verify_branch_merged", lambda repo_dir, ticket: False
    )

    assert RefineStage._is_valid_dedup_target(ctx, t, cand.id, None) is True


def test_valid_target_sibling_different_parent_no_bypass(ctx_factory, monkeypatch):
    """When current ticket and candidate have different parent_ids, the
    sibling bypass does NOT apply and normal branch-merged checks still run."""
    ctx = ctx_factory()
    parent_a = _ticket(ctx, title="Parent A", body="Parent A work")
    parent_b = _ticket(ctx, title="Parent B", body="Parent B work")
    t = _ticket(ctx, title="Consumer migration for: Foo", parent_id=parent_a.id)
    cand = _ticket(ctx, title="Consumer migration for: Foo", parent_id=parent_b.id)
    ctx.service.set_branch(cand.id, "feature/work")
    ctx.service.transition(cand.id, State.DONE, note="implemented the thing")
    cand = ctx.service.get(cand.id)

    # Different parents — bypass does NOT apply; unmerged branch blocks.
    monkeypatch.setattr(
        refine_module, "_verify_branch_merged", lambda repo_dir, ticket: False
    )

    assert RefineStage._is_valid_dedup_target(ctx, t, cand.id, None) is False


def test_valid_target_no_parent_no_bypass(ctx_factory, monkeypatch):
    """When the current ticket has no parent_id, the sibling bypass does
    NOT apply even if the candidate also has no parent."""
    ctx = ctx_factory()
    t = _ticket(ctx)
    cand = _ticket(ctx, title="Other ticket")
    ctx.service.set_branch(cand.id, "feature/work")
    ctx.service.transition(cand.id, State.DONE, note="implemented the thing")
    cand = ctx.service.get(cand.id)

    monkeypatch.setattr(
        refine_module, "_verify_branch_merged", lambda repo_dir, ticket: False
    )

    # No parent on either ticket — bypass not active; unmerged branch blocks.
    assert RefineStage._is_valid_dedup_target(ctx, t, cand.id, None) is False


def test_valid_target_closed_never_done_is_false(ctx_factory):
    ctx = ctx_factory()
    t = _ticket(ctx)
    cand = _ticket(ctx, title="Declined as noise")
    ctx.service.transition(cand.id, State.CLOSED)

    assert RefineStage._is_valid_dedup_target(ctx, t, cand.id, None) is False


def test_valid_target_non_implementation_closure_is_false(ctx_factory):
    ctx = ctx_factory()
    t = _ticket(ctx)
    cand = _ticket(ctx, title="Freshness-closed")
    # Reached DONE via a non-implementation closure (freshness-closed).
    ctx.service.transition(
        cand.id, State.DONE, note=f"{FRESHNESS_STALE_PREFIX} — not found"
    )

    assert RefineStage._is_valid_dedup_target(ctx, t, cand.id, None) is False


def test_valid_target_unmerged_branch_is_false(ctx_factory, monkeypatch):
    ctx = ctx_factory()
    t = _ticket(ctx)
    cand = _ticket(ctx, title="Real implementation")
    ctx.service.set_branch(cand.id, "feature/work")
    ctx.service.transition(cand.id, State.DONE, note="implemented the thing")
    cand = ctx.service.get(cand.id)

    monkeypatch.setattr(
        refine_module, "_verify_branch_merged", lambda repo_dir, ticket: False
    )

    assert RefineStage._is_valid_dedup_target(ctx, t, cand.id, None) is False


def test_valid_target_mark_done_tracker_is_false(ctx_factory):
    """A prior tracking ticket closed by operator mark-done (no branch, no
    implementation) is NOT a valid dedup target — closing a live ticket as
    'duplicate of' it would annihilate the capability (mill #3158)."""
    ctx = ctx_factory()
    t = _ticket(ctx)
    cand = _ticket(ctx, title="Track orphaned PR: test-repo/mill/branch-x")
    ctx.service.mark_done(cand.id, note="resolved by operator triage")
    cand = ctx.service.get(cand.id)
    assert cand.branch is None

    assert RefineStage._is_valid_dedup_target(ctx, t, cand.id, None) is False


def test_valid_target_merged_branch_is_true(ctx_factory, monkeypatch):
    ctx = ctx_factory()
    t = _ticket(ctx)
    cand = _ticket(ctx, title="Real implementation")
    ctx.service.set_branch(cand.id, "feature/work")
    ctx.service.transition(cand.id, State.DONE, note="implemented the thing")
    cand = ctx.service.get(cand.id)

    monkeypatch.setattr(
        refine_module, "_verify_branch_merged", lambda repo_dir, ticket: True
    )

    assert RefineStage._is_valid_dedup_target(ctx, t, cand.id, None) is True


def test_valid_target_no_file_map_overlap_is_false(ctx_factory, monkeypatch):
    """_is_valid_dedup_target returns False when draft paths don't overlap
    with the candidate's declared scope paths."""
    ctx = ctx_factory()
    t = _ticket(ctx)
    cand_body = "## Scope\n\n- `tests/foo/test_bar.py`\n\nSome other text."
    cand = _ticket(ctx, title="Other fix", body=cand_body)
    ctx.service.set_branch(cand.id, "feature/other")
    ctx.service.transition(cand.id, State.DONE, note="implemented the thing")
    cand = ctx.service.get(cand.id)

    monkeypatch.setattr(
        refine_module, "_verify_branch_merged", lambda repo_dir, ticket: True
    )

    draft = "Fix tests/core/test_langfuse_client.py to handle None response"

    assert (
        RefineStage._is_valid_dedup_target(ctx, t, cand.id, None, draft=draft) is False
    )


def test_valid_target_file_map_overlap_is_true(ctx_factory, monkeypatch):
    """_is_valid_dedup_target returns True when draft paths overlap with
    the candidate's declared scope paths."""
    ctx = ctx_factory()
    t = _ticket(ctx)
    cand_body = "## Scope\n\n- `tests/core/test_langfuse_client.py`\n\nSome text."
    cand = _ticket(ctx, title="Other fix", body=cand_body)
    ctx.service.set_branch(cand.id, "feature/other")
    ctx.service.transition(cand.id, State.DONE, note="implemented the thing")
    cand = ctx.service.get(cand.id)

    monkeypatch.setattr(
        refine_module, "_verify_branch_merged", lambda repo_dir, ticket: True
    )

    draft = "Fix tests/core/test_langfuse_client.py to handle None response"

    assert (
        RefineStage._is_valid_dedup_target(ctx, t, cand.id, None, draft=draft) is True
    )


def test_valid_target_draft_none_skips_overlap_check(ctx_factory, monkeypatch):
    """When draft is None (default), the file-map overlap check is skipped
    and existing behaviour is preserved."""
    ctx = ctx_factory()
    t = _ticket(ctx)
    cand_body = "## Scope\n\n- `tests/foo/test_bar.py`\n\nSome text."
    cand = _ticket(ctx, title="Other fix", body=cand_body)
    ctx.service.set_branch(cand.id, "feature/other")
    ctx.service.transition(cand.id, State.DONE, note="implemented the thing")
    cand = ctx.service.get(cand.id)

    monkeypatch.setattr(
        refine_module, "_verify_branch_merged", lambda repo_dir, ticket: True
    )

    # draft=None (default) → overlap check skipped, returns True
    assert RefineStage._is_valid_dedup_target(ctx, t, cand.id, None) is True


def test_valid_target_unknown_candidate_not_ancestor_is_false(ctx_factory, monkeypatch):
    """When the candidate is a commit hash that is NOT an ancestor of
    origin/main, _is_valid_dedup_target returns False."""
    ctx = ctx_factory()
    t = _ticket(ctx)

    class FakeResult:
        returncode = 1

    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: FakeResult())

    # repo_dir is not None → ancestry check fires
    assert (
        RefineStage._is_valid_dedup_target(ctx, t, "a1b2c3d4e5f6", Path("/tmp"))
        is False
    )


def test_valid_target_unknown_candidate_ancestry_git_error_is_true(
    ctx_factory, monkeypatch
):
    """When git merge-base check raises an exception, _is_valid_dedup_target
    returns True (best-effort — never block on git errors)."""
    ctx = ctx_factory()
    t = _ticket(ctx)

    def _boom(*a, **kw):
        raise RuntimeError("git boom")

    monkeypatch.setattr(subprocess, "run", _boom)

    # repo_dir is not None → ancestry check fires and swallows error
    assert (
        RefineStage._is_valid_dedup_target(ctx, t, "a1b2c3d4e5f6", Path("/tmp")) is True
    )


# ===========================================================================
# 3. _run_inflight_advisory
# ===========================================================================


def test_inflight_advisory_epic_returns_draft_unchanged(ctx_factory, monkeypatch):
    ctx = ctx_factory()
    epic = ctx.service.create("Epic", "Epic body", kind=TicketKind.EPIC)
    ws = ctx.service.workspace(epic)

    calls: list = []
    monkeypatch.setattr(
        dedup_top, "find_inflight_overlap", lambda *a, **k: calls.append(1)
    )

    out = RefineStage._run_inflight_advisory(ctx, epic, _DEDUP_DRAFT, ws, ctx.settings)

    assert out == _DEDUP_DRAFT
    assert calls == []


def test_inflight_advisory_child_returns_draft_unchanged(ctx_factory, monkeypatch):
    ctx = ctx_factory()
    parent = ctx.service.create("Parent", "Parent body", kind=TicketKind.EPIC)
    child = ctx.service.create("Child", "Child body", parent_id=parent.id)
    ws = ctx.service.workspace(child)

    calls: list = []
    monkeypatch.setattr(
        dedup_top, "find_inflight_overlap", lambda *a, **k: calls.append(1)
    )

    out = RefineStage._run_inflight_advisory(ctx, child, _DEDUP_DRAFT, ws, ctx.settings)

    assert out == _DEDUP_DRAFT
    assert calls == []


def test_inflight_advisory_trivial_draft_returns_unchanged(ctx_factory, monkeypatch):
    ctx = ctx_factory()
    t = _ticket(ctx)
    ws = ctx.service.workspace(t)

    calls: list = []
    monkeypatch.setattr(
        dedup_top, "find_inflight_overlap", lambda *a, **k: calls.append(1)
    )

    out = RefineStage._run_inflight_advisory(ctx, t, "short", ws, ctx.settings)

    assert out == "short"
    assert calls == []


def test_inflight_advisory_no_overlap_returns_unchanged(ctx_factory, monkeypatch):
    ctx = ctx_factory()
    t = _ticket(ctx)
    ws = ctx.service.workspace(t)

    monkeypatch.setattr(dedup_top, "find_inflight_overlap", lambda *a, **k: None)

    out = RefineStage._run_inflight_advisory(ctx, t, _DEDUP_DRAFT, ws, ctx.settings)

    assert out == _DEDUP_DRAFT


def test_inflight_advisory_overlap_annotates_draft(ctx_factory, monkeypatch):
    ctx = ctx_factory()
    t = _ticket(ctx)
    ws = ctx.service.workspace(t)

    sentinel = "ANNOTATED DRAFT BODY with the advisory note prepended."

    monkeypatch.setattr(
        dedup_top, "find_inflight_overlap", lambda *a, **k: "overlaps ticket-xyz"
    )
    monkeypatch.setattr(
        dedup_top, "annotate_child_body", lambda body, note, **k: sentinel
    )

    out = RefineStage._run_inflight_advisory(ctx, t, _DEDUP_DRAFT, ws, ctx.settings)

    assert out == sentinel
    assert out != _DEDUP_DRAFT
    # Workspace description was updated with the annotated draft.
    assert ws.read_description() == sentinel


# ===========================================================================
# 4. _run_freshness_gate
# ===========================================================================


def test_freshness_gate_disabled_returns_none(ctx_factory, monkeypatch):
    ctx = ctx_factory()  # freshness_gate_enabled defaults to False
    t = _ticket(ctx)

    calls: list = []
    monkeypatch.setattr(
        freshness_mod, "run_freshness_check", lambda **k: calls.append(1)
    )

    out = RefineStage._run_freshness_gate(ctx, t, _DEDUP_DRAFT, None, ctx.settings)

    assert out is None
    assert calls == []


def test_freshness_gate_trivial_draft_returns_none(ctx_factory, monkeypatch):
    ctx = ctx_factory(freshness_gate_enabled=True)
    t = _ticket(ctx)

    calls: list = []
    monkeypatch.setattr(
        freshness_mod, "run_freshness_check", lambda **k: calls.append(1)
    )

    out = RefineStage._run_freshness_gate(ctx, t, "short", None, ctx.settings)

    assert out is None
    assert calls == []


def test_freshness_gate_stale_routes_to_done(ctx_factory, monkeypatch):
    ctx = ctx_factory(freshness_gate_enabled=True)
    t = _ticket(ctx)

    monkeypatch.setattr(
        freshness_mod,
        "run_freshness_check",
        lambda *, draft, repo_dir=None, **k: {"stale": True, "reason": "not on HEAD"},
    )

    out = RefineStage._run_freshness_gate(ctx, t, _DEDUP_DRAFT, None, ctx.settings)

    assert out is not None
    assert out.next_state is State.DONE
    assert out.note.startswith(FRESHNESS_STALE_PREFIX)


def test_freshness_gate_fresh_returns_none(ctx_factory, monkeypatch):
    ctx = ctx_factory(freshness_gate_enabled=True)
    t = _ticket(ctx)

    monkeypatch.setattr(
        freshness_mod,
        "run_freshness_check",
        lambda *, draft, repo_dir=None, **k: {"stale": False, "reason": "fresh"},
    )

    out = RefineStage._run_freshness_gate(ctx, t, _DEDUP_DRAFT, None, ctx.settings)

    assert out is None


def test_freshness_gate_check_raises_is_swallowed(ctx_factory, monkeypatch):
    ctx = ctx_factory(freshness_gate_enabled=True)
    t = _ticket(ctx)

    def _boom(**k):
        raise RuntimeError("freshness boom")

    monkeypatch.setattr(freshness_mod, "run_freshness_check", _boom)

    out = RefineStage._run_freshness_gate(ctx, t, _DEDUP_DRAFT, None, ctx.settings)

    assert out is None


# ===========================================================================
# 5. _run_obsolescence_gate
# ===========================================================================


def test_obsolescence_gate_disabled_returns_none(ctx_factory, monkeypatch):
    ctx = ctx_factory()  # obsolescence_gate_enabled defaults to False
    t = _ticket(ctx, source="agent_check")

    calls: list = []
    monkeypatch.setattr(
        obsolescence_mod, "run_obsolescence_check", lambda **k: calls.append(1)
    )

    out = RefineStage._run_obsolescence_gate(ctx, t, _DEDUP_DRAFT, None, ctx.settings)

    assert out is None
    assert calls == []


def test_obsolescence_gate_trivial_draft_returns_none(ctx_factory, monkeypatch):
    ctx = ctx_factory(obsolescence_gate_enabled=True)
    t = _ticket(ctx, source="agent_check")

    calls: list = []
    monkeypatch.setattr(
        obsolescence_mod, "run_obsolescence_check", lambda **k: calls.append(1)
    )

    out = RefineStage._run_obsolescence_gate(ctx, t, "short", None, ctx.settings)

    assert out is None
    assert calls == []


def test_obsolescence_gate_user_authored_returns_none(ctx_factory, monkeypatch):
    ctx = ctx_factory(obsolescence_gate_enabled=True)
    # Default source is USER.
    t = _ticket(ctx)
    assert t.source == SourceKind.USER

    calls: list = []
    monkeypatch.setattr(
        obsolescence_mod, "run_obsolescence_check", lambda **k: calls.append(1)
    )

    out = RefineStage._run_obsolescence_gate(ctx, t, _DEDUP_DRAFT, None, ctx.settings)

    assert out is None
    assert calls == []


def test_obsolescence_gate_obsolete_routes_to_done(ctx_factory, monkeypatch):
    ctx = ctx_factory(obsolescence_gate_enabled=True)
    t = _ticket(ctx, source="agent_check")

    monkeypatch.setattr(
        obsolescence_mod,
        "run_obsolescence_check",
        lambda *, settings, draft_title, draft_body, repo_dir=None, **k: {
            "obsolete": True,
            "reason": "gap already resolved",
        },
    )

    out = RefineStage._run_obsolescence_gate(ctx, t, _DEDUP_DRAFT, None, ctx.settings)

    assert out is not None
    assert out.next_state is State.DONE
    assert out.note.startswith(OBSOLESCENCE_GAP_PREFIX)


def test_obsolescence_gate_not_obsolete_returns_none(ctx_factory, monkeypatch):
    ctx = ctx_factory(obsolescence_gate_enabled=True)
    t = _ticket(ctx, source="agent_check")

    monkeypatch.setattr(
        obsolescence_mod,
        "run_obsolescence_check",
        lambda *, settings, draft_title, draft_body, repo_dir=None, **k: {
            "obsolete": False,
            "reason": "gap still exists",
        },
    )

    out = RefineStage._run_obsolescence_gate(ctx, t, _DEDUP_DRAFT, None, ctx.settings)

    assert out is None


def test_obsolescence_gate_check_raises_is_swallowed(ctx_factory, monkeypatch):
    ctx = ctx_factory(obsolescence_gate_enabled=True)
    t = _ticket(ctx, source="agent_check")

    def _boom(**k):
        raise RuntimeError("obsolescence boom")

    monkeypatch.setattr(obsolescence_mod, "run_obsolescence_check", _boom)

    out = RefineStage._run_obsolescence_gate(ctx, t, _DEDUP_DRAFT, None, ctx.settings)

    assert out is None


# ===========================================================================
# 6. _run_inflight_advisory — CI fingerprint label path
# ===========================================================================

_CI_DRAFT_BODY = """\
**Workflow:** CI
**Path:** .github/workflows/ci.yml
**Branch:** main
**Run:** [1234567890](https://github.com/owner/repo/actions/runs/1234567890)
**Commit:** `abc123def456`
**Created:** 2024-01-15T10:30:45.123456+00:00

Error: process completed with exit code 1.
error: could not find `--no-emit-project` flag
"""


def test_inflight_advisory_ci_stores_fingerprint_label(ctx_factory, monkeypatch):
    """When the ticket source is CI, the fingerprint label is stored on
    the ticket via set_labels (idempotent — only once)."""
    import json

    ctx = ctx_factory()
    t = _ticket(ctx, source="ci")
    ws = ctx.service.workspace(t)

    # Suppress overlap so we only observe the label side-effect.
    monkeypatch.setattr(dedup_top, "find_inflight_overlap", lambda *a, **k: None)

    _ = RefineStage._run_inflight_advisory(ctx, t, _CI_DRAFT_BODY, ws, ctx.settings)

    # Re-fetch ticket; verify a ci_fp: label was stored.
    t2 = ctx.service.get(t.id)
    assert t2.labels is not None
    labels = json.loads(t2.labels)
    ci_fp_labels = [lbl for lbl in labels if lbl.startswith("ci_fp:")]
    assert len(ci_fp_labels) == 1
    assert len(ci_fp_labels[0]) == len("ci_fp:") + 16  # ci_fp: + 16 hex chars


def test_inflight_advisory_ci_label_storage_is_idempotent(ctx_factory, monkeypatch):
    """Calling _run_inflight_advisory twice on the same CI ticket does
    not duplicate the ci_fp: label."""
    import json

    ctx = ctx_factory()
    t = _ticket(ctx, source="ci")
    ws = ctx.service.workspace(t)

    monkeypatch.setattr(dedup_top, "find_inflight_overlap", lambda *a, **k: None)

    RefineStage._run_inflight_advisory(ctx, t, _CI_DRAFT_BODY, ws, ctx.settings)
    # Second call with same draft — must not add a duplicate label.
    RefineStage._run_inflight_advisory(ctx, t, _CI_DRAFT_BODY, ws, ctx.settings)

    t2 = ctx.service.get(t.id)
    labels = json.loads(t2.labels)
    ci_fp_labels = [lbl for lbl in labels if lbl.startswith("ci_fp:")]
    assert len(ci_fp_labels) == 1


def test_inflight_advisory_ci_passes_dedup_labels(ctx_factory, monkeypatch):
    """When the ticket source is CI, dedup_labels is computed and passed
    to find_inflight_overlap."""
    ctx = ctx_factory()
    t = _ticket(ctx, source="ci")
    ws = ctx.service.workspace(t)

    captured: list = []

    def _spy(*a, dedup_labels=None, **k):
        captured.append(dedup_labels)

    monkeypatch.setattr(dedup_top, "find_inflight_overlap", _spy)

    RefineStage._run_inflight_advisory(ctx, t, _CI_DRAFT_BODY, ws, ctx.settings)

    assert len(captured) == 1
    assert captured[0] is not None
    assert len(captured[0]) == 1
    assert captured[0][0].startswith("ci_fp:")


def test_inflight_advisory_non_ci_does_not_store_labels(ctx_factory, monkeypatch):
    """Non-CI tickets never get ci_fp: labels and pass dedup_labels=None."""
    ctx = ctx_factory()
    t = _ticket(ctx, source="trace_review")  # NOT CI
    ws = ctx.service.workspace(t)

    captured: list = []

    def _spy(*a, dedup_labels=None, **k):
        captured.append(dedup_labels)

    monkeypatch.setattr(dedup_top, "find_inflight_overlap", _spy)

    RefineStage._run_inflight_advisory(ctx, t, _DEDUP_DRAFT, ws, ctx.settings)

    assert captured == [None]
    t2 = ctx.service.get(t.id)
    # No ci_fp: labels were added.
    if t2.labels:
        import json

        labels = json.loads(t2.labels)
        assert not any(lbl.startswith("ci_fp:") for lbl in labels)


def test_inflight_advisory_ci_label_preserves_existing_labels(ctx_factory, monkeypatch):
    """When the CI ticket already has other labels, the ci_fp: label is
    appended without disturbing them."""
    import json

    ctx = ctx_factory()
    t = _ticket(ctx, source="ci")
    ctx.service.set_labels(t.id, ["priority:high", "area:ci"])
    ws = ctx.service.workspace(t)

    monkeypatch.setattr(dedup_top, "find_inflight_overlap", lambda *a, **k: None)

    RefineStage._run_inflight_advisory(ctx, t, _CI_DRAFT_BODY, ws, ctx.settings)

    t2 = ctx.service.get(t.id)
    labels = json.loads(t2.labels)
    assert "priority:high" in labels
    assert "area:ci" in labels
    ci_fp_labels = [lbl for lbl in labels if lbl.startswith("ci_fp:")]
    assert len(ci_fp_labels) == 1


def test_inflight_advisory_ci_overlap_end_to_end(ctx_factory, monkeypatch):
    """End-to-end: two CI tickets with same error fingerprint are flagged
    as duplicates; two with different fingerprints are not."""
    ctx = ctx_factory()
    # First CI ticket (the "prior").
    t1 = _ticket(ctx, title="CI failure: CI on main", source="ci")
    ws1 = ctx.service.workspace(t1)
    # Write the CI draft body.
    ws1.write_description(_CI_DRAFT_BODY)

    # Run advisory on t1 — stores its fingerprint label, no overlap yet.
    monkeypatch.setattr(dedup_top, "find_inflight_overlap", lambda *a, **k: None)
    RefineStage._run_inflight_advisory(ctx, t1, _CI_DRAFT_BODY, ws1, ctx.settings)

    # Second CI ticket with SAME error fingerprint (different run metadata).
    same_error_body = (
        _CI_DRAFT_BODY.replace("1234567890", "9999999999")
        .replace("abc123def456", "deadbeef9999")
        .replace("2024-01-15T10:30:45.123456+00:00", "2024-06-15T08:00:00Z")
    )
    t2 = _ticket(ctx, title="CI failure: CI on main", source="ci")
    ws2 = ctx.service.workspace(t2)
    ws2.write_description(same_error_body)

    # Now let find_inflight_overlap run for real (not mocked).
    monkeypatch.undo()
    # But we need to control the overlap result.  The real find_inflight_overlap
    # calls find_prior_matching_ticket which checks labels.  t1 now has the
    # ci_fp label, and t2 will get the same one via _ci_draft_fingerprint.
    # So the label should match.

    result = RefineStage._run_inflight_advisory(
        ctx, t2, same_error_body, ws2, ctx.settings
    )
    # The draft should be annotated with a warning.
    assert "[!warning]" in result
    assert t1.id in result


def test_inflight_advisory_ci_different_fingerprint_no_overlap(
    ctx_factory, monkeypatch
):
    """Two CI tickets with DIFFERENT error fingerprints do NOT flag each
    other — the title-only fallback is suppressed."""
    ctx = ctx_factory()
    # First CI ticket.
    t1 = _ticket(ctx, title="CI failure: CI on main", source="ci")
    ws1 = ctx.service.workspace(t1)
    ws1.write_description(_CI_DRAFT_BODY)

    # Run advisory on t1 — stores its fingerprint.
    saved = []

    def _capture_overlap(*a, **k):
        saved.append(k)

    monkeypatch.setattr(dedup_top, "find_inflight_overlap", _capture_overlap)
    RefineStage._run_inflight_advisory(ctx, t1, _CI_DRAFT_BODY, ws1, ctx.settings)
    monkeypatch.undo()

    # Second CI ticket with DIFFERENT error.
    different_body = """\
**Workflow:** CI
**Path:** .github/workflows/ci.yml
**Branch:** main
**Run:** [5555555555](https://github.com/owner/repo/actions/runs/5555555555)
**Commit:** `ccccddddeeee`
**Created:** 2024-06-14T22:11:33Z

Error: process completed with exit code 1.
error: missing `contents:read` permission
"""
    t2 = _ticket(ctx, title="CI failure: CI on main", source="ci")
    ws2 = ctx.service.workspace(t2)
    ws2.write_description(different_body)

    result = RefineStage._run_inflight_advisory(
        ctx, t2, different_body, ws2, ctx.settings
    )
    # No annotation — fingerprints differ, title fallback suppressed.
    assert "[!warning]" not in result


# ===========================================================================
# 8. _verify_advisory_dedup
# ===========================================================================

_ADVISORY = (
    "> [!warning] Possible duplicate of {cand_id} "
    "('Some ticket title') — matched on file path `src/foo.py`\n"
    ">\n"
    "> _Advisory flag from draft-intake pre-refine dedup; "
    "verify and close as duplicate during refine if confirmed._\n"
    "\n"
)
_BODY = "## Problem\n\nThe real draft body.\n"
_DRAFT_WITH_ADVISORY = _ADVISORY + _BODY


def test_advisory_dedup_disabled_returns_draft_unchanged(ctx_factory):
    ctx = ctx_factory()
    ctx.settings.refine_advisory_dedup_enabled = False
    t = _ticket(ctx)
    ws = ctx.service.workspace(t)

    out = RefineStage._verify_advisory_dedup(
        ctx, t, _DRAFT_WITH_ADVISORY.format(cand_id="x"), None, ws, ctx.settings
    )
    assert out == _DRAFT_WITH_ADVISORY.format(cand_id="x")


def test_advisory_dedup_no_advisory_returns_unchanged(ctx_factory, monkeypatch):
    ctx = ctx_factory()
    ctx.settings.refine_advisory_dedup_enabled = True
    t = _ticket(ctx)
    ws = ctx.service.workspace(t)

    calls: list = []
    monkeypatch.setattr(agents_dedup, "run_dedup_check", lambda **kw: calls.append(1))

    out = RefineStage._verify_advisory_dedup(ctx, t, _BODY, None, ws, ctx.settings)
    assert out == _BODY
    assert calls == []  # No LLM call when no advisory


def test_advisory_dedup_candidate_not_found_strips_advisory(ctx_factory):
    ctx = ctx_factory()
    ctx.settings.refine_advisory_dedup_enabled = True
    t = _ticket(ctx)
    ws = ctx.service.workspace(t)

    out = RefineStage._verify_advisory_dedup(
        ctx,
        t,
        _DRAFT_WITH_ADVISORY.format(cand_id="nonexistent-id"),
        None,
        ws,
        ctx.settings,
    )
    # Advisory stripped, body returned.
    assert "Possible duplicate of" not in out
    assert _BODY in out
    # Workspace description was updated with the cleaned draft.
    assert "Possible duplicate of" not in ws.read_description()
    assert _BODY in ws.read_description()


def test_advisory_dedup_unrefined_draft_target_strips_advisory(
    ctx_factory, monkeypatch
):
    """When the candidate is an un-refined DRAFT (invalid dedup target),
    the advisory is stripped and refine proceeds."""
    ctx = ctx_factory()
    ctx.settings.refine_advisory_dedup_enabled = True
    t = _ticket(ctx)
    # Candidate is an un-refined DRAFT — valid dedup target check fails.
    cand = _ticket(ctx, title="Some candidate", body=_BODY)
    ws = ctx.service.workspace(t)

    monkeypatch.setattr(
        agents_dedup,
        "run_dedup_check",
        _mock_dedup(duplicate_of=cand.id, already_done=None, reason="same idea"),
    )

    out = RefineStage._verify_advisory_dedup(
        ctx,
        t,
        _DRAFT_WITH_ADVISORY.format(cand_id=cand.id),
        None,
        ws,
        ctx.settings,
    )
    # Should strip advisory, not be an Outcome.
    assert not isinstance(out, Outcome)
    assert "Possible duplicate of" not in out
    assert _BODY in out


def test_advisory_dedup_confirmed_duplicate_short_circuits(ctx_factory, monkeypatch):
    """When the cheap check returns duplicate_of a valid target,
    the gate returns Outcome(State.DONE, ...)."""
    ctx = ctx_factory()
    ctx.settings.refine_advisory_dedup_enabled = True
    t = _ticket(ctx)
    # Candidate: a DONE ticket with a merged branch (valid target).
    cand = _ticket(ctx, title="Already shipped", body=_BODY)
    ctx.service.set_branch(cand.id, "feature/already-shipped")
    ctx.service.transition(cand.id, State.DONE, note="implemented the thing")
    cand = ctx.service.get(cand.id)
    ws = ctx.service.workspace(t)

    monkeypatch.setattr(
        agents_dedup,
        "run_dedup_check",
        _mock_dedup(duplicate_of=cand.id, already_done=None, reason="same idea"),
    )
    monkeypatch.setattr(
        refine_module, "_verify_branch_merged", lambda repo_dir, ticket: True
    )

    out = RefineStage._verify_advisory_dedup(
        ctx,
        t,
        _DRAFT_WITH_ADVISORY.format(cand_id=cand.id),
        None,
        ws,
        ctx.settings,
    )
    assert isinstance(out, Outcome)
    assert out.next_state is State.DONE
    assert out.note.startswith(DEDUP_DUPLICATE_PREFIX)
    assert cand.id in out.note


def test_advisory_dedup_confirmed_already_done_short_circuits(ctx_factory, monkeypatch):
    """When the cheap check returns already_done for a valid target,
    the gate returns Outcome(State.DONE, ...)."""
    ctx = ctx_factory()
    ctx.settings.refine_advisory_dedup_enabled = True
    t = _ticket(ctx)
    cand = _ticket(ctx, title="Already done", body=_BODY)
    ctx.service.set_branch(cand.id, "feature/already-done")
    ctx.service.transition(cand.id, State.DONE, note="implemented the thing")
    cand = ctx.service.get(cand.id)
    ws = ctx.service.workspace(t)

    monkeypatch.setattr(
        agents_dedup,
        "run_dedup_check",
        _mock_dedup(duplicate_of=None, already_done=cand.id, reason="commit found"),
    )
    monkeypatch.setattr(
        refine_module, "_verify_branch_merged", lambda repo_dir, ticket: True
    )

    out = RefineStage._verify_advisory_dedup(
        ctx,
        t,
        _DRAFT_WITH_ADVISORY.format(cand_id=cand.id),
        None,
        ws,
        ctx.settings,
    )
    assert isinstance(out, Outcome)
    assert out.next_state is State.DONE
    assert out.note.startswith(DEDUP_ALREADY_DONE_PREFIX)
    assert cand.id in out.note


def test_advisory_dedup_no_match_strips_advisory(ctx_factory, monkeypatch):
    """When the cheap check returns no duplicate_of/already_done,
    the advisory is stripped and refine proceeds."""
    ctx = ctx_factory()
    ctx.settings.refine_advisory_dedup_enabled = True
    t = _ticket(ctx)
    cand = _ticket(ctx, title="Other thing", body="Something else entirely")
    ws = ctx.service.workspace(t)

    monkeypatch.setattr(
        agents_dedup,
        "run_dedup_check",
        _mock_dedup(duplicate_of=None, already_done=None, reason="no match"),
    )

    out = RefineStage._verify_advisory_dedup(
        ctx,
        t,
        _DRAFT_WITH_ADVISORY.format(cand_id=cand.id),
        None,
        ws,
        ctx.settings,
    )
    assert not isinstance(out, Outcome)
    assert "Possible duplicate of" not in out
    assert _BODY in out
    # Workspace was persisted.
    assert "Possible duplicate of" not in ws.read_description()


def test_advisory_dedup_check_raises_strips_advisory(ctx_factory, monkeypatch):
    """When run_dedup_check raises, the advisory is stripped and refine proceeds."""
    ctx = ctx_factory()
    ctx.settings.refine_advisory_dedup_enabled = True
    t = _ticket(ctx)
    cand = _ticket(ctx, title="Some candidate", body=_BODY)
    ws = ctx.service.workspace(t)

    def _boom(**kw):
        raise RuntimeError("dedup boom")

    monkeypatch.setattr(agents_dedup, "run_dedup_check", _boom)

    out = RefineStage._verify_advisory_dedup(
        ctx,
        t,
        _DRAFT_WITH_ADVISORY.format(cand_id=cand.id),
        None,
        ws,
        ctx.settings,
    )
    assert not isinstance(out, Outcome)
    assert "Possible duplicate of" not in out
    assert _BODY in out


def test_advisory_dedup_outer_exception_returns_draft_unchanged(
    ctx_factory, monkeypatch
):
    """When something else raises (e.g. ctx.service.get raises),
    the gate returns the draft unchanged so refine always proceeds."""
    ctx = ctx_factory()
    ctx.settings.refine_advisory_dedup_enabled = True
    t = _ticket(ctx)
    ws = ctx.service.workspace(t)

    draft = _DRAFT_WITH_ADVISORY.format(cand_id="will-boom")

    def _boom_get(tid):
        raise RuntimeError("service boom")

    monkeypatch.setattr(ctx.service, "get", _boom_get)

    out = RefineStage._verify_advisory_dedup(ctx, t, draft, None, ws, ctx.settings)
    # Best-effort: returns draft unchanged.
    assert out == draft


def test_advisory_dedup_draft_without_leading_blank_line_after_block(
    ctx_factory, monkeypatch
):
    """The advisory strip handles the case where there's no blank line
    between the blockquote and the body."""
    ctx = ctx_factory()
    ctx.settings.refine_advisory_dedup_enabled = True
    t = _ticket(ctx)
    cand = _ticket(ctx, title="Other thing", body="Something else entirely")
    ws = ctx.service.workspace(t)

    # No blank line between blockquote and body.
    draft_no_blank = (
        f"> [!warning] Possible duplicate of {cand.id} "
        "('Some ticket title') — matched on file path `src/foo.py`\n"
        ">\n"
        "> _Advisory flag from draft-intake pre-refine dedup; "
        "verify and close as duplicate during refine if confirmed._\n"
        "## Problem\n\nThe real draft body.\n"
    )

    monkeypatch.setattr(
        agents_dedup,
        "run_dedup_check",
        _mock_dedup(duplicate_of=None, already_done=None, reason="no match"),
    )

    out = RefineStage._verify_advisory_dedup(
        ctx, t, draft_no_blank, None, ws, ctx.settings
    )
    assert not isinstance(out, Outcome)
    assert "Possible duplicate of" not in out
    assert "The real draft body" in out


# ===========================================================================
# _run_doc_only_gate
# ===========================================================================


def test_doc_only_gate_skip_without_require_approval(ctx_factory):
    """When require_approval is false, doc-only gate still triggers (auto-approve
    is always-on) but the approval context doesn't need the gate."""
    ctx = ctx_factory(require_approval=False)
    body = "Update `docs/guide.md` with setup instructions"
    t = _ticket(ctx, body=body)
    ws = ctx.service.workspace(t)

    out = RefineStage._run_doc_only_gate(ctx, t, body, t.title, ws, ctx.settings)
    # Auto-approve is always-on, so doc-only gate still returns READY.
    assert out is not None
    assert out.next_state is State.READY


def test_doc_only_gate_docs_only_returns_ready(ctx_factory):
    ctx = ctx_factory()
    body = "Update `docs/guide.md` with setup instructions"
    t = _ticket(ctx, body=body)
    ws = ctx.service.workspace(t)

    out = RefineStage._run_doc_only_gate(ctx, t, body, t.title, ws, ctx.settings)
    assert out is not None
    assert out.next_state is State.READY
    assert "Documentation-only change" in out.note


def test_doc_only_gate_code_file_returns_none(ctx_factory):
    ctx = ctx_factory()
    body = "Fix `src/robotsix_mill/core.py` import"
    t = _ticket(ctx, body=body)
    ws = ctx.service.workspace(t)

    out = RefineStage._run_doc_only_gate(ctx, t, body, t.title, ws, ctx.settings)
    assert out is None


def test_doc_only_gate_no_file_paths_returns_none(ctx_factory):
    ctx = ctx_factory()
    body = "Fix the widget loader retry logic"
    t = _ticket(ctx, body=body)
    ws = ctx.service.workspace(t)

    out = RefineStage._run_doc_only_gate(ctx, t, body, t.title, ws, ctx.settings)
    assert out is None


def test_doc_only_gate_changelog_is_doc_only(ctx_factory):
    ctx = ctx_factory()
    body = "Update `CHANGELOG.md` with the 0.1.0 release notes"
    t = _ticket(ctx, body=body)
    ws = ctx.service.workspace(t)

    out = RefineStage._run_doc_only_gate(ctx, t, body, t.title, ws, ctx.settings)
    assert out is not None
    assert out.next_state is State.READY


def test_doc_only_gate_writes_artifacts(ctx_factory):
    ctx = ctx_factory()
    body = "Fix typo in `README.md`"
    t = _ticket(ctx, body=body)
    ws = ctx.service.workspace(t)

    RefineStage._run_doc_only_gate(ctx, t, body, t.title, ws, ctx.settings)

    draft_original = ws.artifacts_dir / "draft-original.md"
    assert draft_original.exists()
    assert "README.md" in draft_original.read_text()

    file_map = ws.artifacts_dir / "file_map.json"
    assert file_map.exists()


# ===========================================================================
# Workflow portability gate
# ===========================================================================


def test_workflow_portability_gate_detects_state_sync(ctx_factory):
    """Gate catches state_sync proposal on a non-mill board."""
    ctx = ctx_factory()
    body = (
        "Add a `.robotsix-mill/periodic/state_sync.yaml` presence file "
        "to enable state syncing on the cf82 repo."
    )
    t = _ticket(ctx, title="Enable state_sync on cf82", body=body)
    # Simulate a non-mill board_id (the gate reads ticket.board_id).
    t.board_id = "cf82"

    out = RefineStage._run_workflow_portability_gate(ctx, t, body, t.title)
    assert out is not None
    assert out.next_state is State.DONE
    assert "state_sync" in out.note
    assert "not portable" in out.note


def test_workflow_portability_gate_allows_mill_board(ctx_factory):
    """Internal workflows ARE valid on the robotsix-mill board."""
    ctx = ctx_factory()
    body = (
        "Add a `.robotsix-mill/periodic/state_sync.yaml` presence file "
        "to enable state syncing."
    )
    t = _ticket(ctx, title="Enable state_sync", body=body)
    t.board_id = "robotsix-mill"

    out = RefineStage._run_workflow_portability_gate(ctx, t, body, t.title)
    assert out is None


def test_workflow_portability_gate_allows_portable_workflow(ctx_factory):
    """Portable workflows are not blocked on any board."""
    ctx = ctx_factory()
    body = (
        "Add a `.robotsix-mill/periodic/audit.yaml` presence file "
        "to enable auditing on the cf82 repo."
    )
    t = _ticket(ctx, title="Enable audit on cf82", body=body)
    t.board_id = "cf82"

    out = RefineStage._run_workflow_portability_gate(ctx, t, body, t.title)
    assert out is None


def test_workflow_portability_gate_no_match_returns_none(ctx_factory):
    """Drafts without presence-file patterns pass through."""
    ctx = ctx_factory()
    body = "Update src/foo.py to fix the widget retry loop"
    t = _ticket(ctx, title="Fix a bug", body=body)
    t.board_id = "cf82"

    out = RefineStage._run_workflow_portability_gate(ctx, t, body, t.title)
    assert out is None


# ===========================================================================
# Scope-triage repo-awareness gate
# ===========================================================================


def _make_repo(tmp_path: Path, files: dict[str, str]) -> Path:
    """Create a single-commit git repo at ``tmp_path/repo``."""
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "config", "user.email", "t@example.com"],
        check=True,
    )
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
    for rel, content in files.items():
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "init"], check=True)
    return repo


def test_scope_triage_repo_awareness_rejects_ci_fix_misroute(ctx_factory, tmp_path):
    """A mill stage name absent from the repo is rejected pre-implement."""
    ctx = ctx_factory()
    title = "cap ci_fix stage LLM input"
    body = "cap ci_fix stage LLM input to bound token usage"
    t = _ticket(ctx, title=title, body=body)
    repo = _make_repo(tmp_path, {"src/game.py": "def play():\n    return 1\n"})

    out = RefineStage._run_scope_triage_repo_awareness_gate(ctx, t, body, title, repo)
    assert out is not None
    assert out.next_state is State.DONE
    assert "ci_fix" in out.note
    assert "wrong board" in out.note


def test_scope_triage_repo_awareness_rejects_implement_stage_misroute(
    ctx_factory, tmp_path
):
    """Generic-word stage names are flagged via the '<name> stage' phrase."""
    ctx = ctx_factory()
    title = "bound implement stage LLM input"
    body = "bound implement stage LLM input to a per-call cap"
    t = _ticket(ctx, title=title, body=body)
    repo = _make_repo(tmp_path, {"src/game.py": "def play():\n    return 1\n"})

    out = RefineStage._run_scope_triage_repo_awareness_gate(ctx, t, body, title, repo)
    assert out is not None
    assert out.next_state is State.DONE
    assert "implement stage" in out.note


def test_scope_triage_repo_awareness_allows_generic_terms(ctx_factory, tmp_path):
    """Generic words like fix/test/config never trigger the gate."""
    ctx = ctx_factory()
    title = "Fix login form"
    body = (
        "Fix the login form so the user can authenticate and update the "
        "config file to point at the new endpoint."
    )
    t = _ticket(ctx, title=title, body=body)
    repo = _make_repo(tmp_path, {"src/game.py": "def play():\n    return 1\n"})

    out = RefineStage._run_scope_triage_repo_awareness_gate(ctx, t, body, title, repo)
    assert out is None


def test_scope_triage_repo_awareness_allows_term_present_in_repo(ctx_factory, tmp_path):
    """A domain term that IS in the repo does not trigger a rejection."""
    ctx = ctx_factory()
    title = "cap ci_fix stage LLM input"
    body = "cap ci_fix stage LLM input to bound token usage"
    t = _ticket(ctx, title=title, body=body)
    repo = _make_repo(
        tmp_path,
        {
            "src/game.py": "def ci_fix():\n    return 1\n",
            "docs/pipeline.md": "The ci_fix stage runs after CI fails.",
        },
    )

    out = RefineStage._run_scope_triage_repo_awareness_gate(ctx, t, body, title, repo)
    assert out is None


def test_scope_triage_repo_awareness_allows_repo_local_mill_onboarding(
    ctx_factory, tmp_path
):
    """A repo-local ``.robotsix-mill/`` onboarding ticket is not a mis-route.

    Its deliverable lives inside the target repo's own tree, so the mill
    concepts it cites (``scope-triage``, periodic agents) are legitimate
    and must not trigger the repo-awareness gate.
    """
    ctx = ctx_factory()
    title = "Add .robotsix-mill/ config for browser repo"
    body = (
        "Create `.robotsix-mill/config.yaml` and "
        "`.robotsix-mill/periodic/audit.yaml` so the mill scope-triage "
        "and periodic agents run against this repo."
    )
    t = _ticket(ctx, title=title, body=body)
    repo = _make_repo(tmp_path, {"src/game.py": "def play():\n    return 1\n"})

    out = RefineStage._run_scope_triage_repo_awareness_gate(ctx, t, body, title, repo)
    assert out is None


def test_scope_triage_repo_awareness_skips_without_repo(ctx_factory):
    """With no repo to grep, the gate falls through to the LLM triage."""
    ctx = ctx_factory()
    title = "cap ci_fix stage LLM input"
    body = "cap ci_fix stage LLM input to bound token usage"
    t = _ticket(ctx, title=title, body=body)

    out = RefineStage._run_scope_triage_repo_awareness_gate(ctx, t, body, title, None)
    assert out is None


def test_scope_triage_repo_awareness_skips_meta_board(ctx_factory, tmp_path):
    """Meta-board tickets are cross-repo — the gate must not grep them."""
    ctx = ctx_factory()
    title = "cap ci_fix stage LLM input"
    body = "cap ci_fix stage LLM input to bound token usage"
    t = _ticket(ctx, title=title, body=body)
    t.board_id = "meta"
    repo = _make_repo(tmp_path, {"src/game.py": "def play():\n    return 1\n"})

    out = RefineStage._run_scope_triage_repo_awareness_gate(ctx, t, body, title, repo)
    assert out is None


# Verbatim description of ghwf ticket 63f9, wrongly closed by the gate
# because the narrative named the reporting "implement agent".
_GHWF_63F9_TITLE = (
    "docker-release.yml: add a GHCR push-retry input (unknown-blob race) so "
    "consumers can drop their inline retry loops"
)
_GHWF_63F9_BODY = (
    "Lineage: re-filed by the operator drain on 2026-10-26 from "
    "20261026T111032Z-robotsix-github-workflows-add-ghcr-push-01b3 "
    "(robotsix-browser board), which was filed by the implement agent's "
    "report_issue on the HOST board although the change belongs in "
    "robotsix-github-workflows (capability gap: mill ticket "
    "20261023T162255Z-…-a0b6 `draft_repo_ids`).\n\n"
    "**Reported by the `implement` agent** (category: workflow-improvement)\n\n"
    "robotsix-browser's ci.yml `publish` job used a bespoke 5-attempt "
    "`retry_push` loop (10 s backoff) to work around GHCR's intermittent "
    '"unknown blob" blob-upload race during `docker push`. That job now '
    "calls the shared `docker-release.yml` (pinned v1.3.0, 05d872b). "
    "docker-release pushes through `docker/build-push-action` twice (the "
    "by-digest base and the hardened tagged image) and has no retry, so a "
    "transient GHCR failure now fails the main publish. Proposal: add a "
    "retry input to docker-release.yml, e.g. `push-retries` (default 1 = "
    "current behaviour). It could re-run the push steps, or wrap them in a "
    "retry composite action. Fleet repos (memory, calendar, file-hub, "
    "cost-monitor, browser) could then opt in. Until this ships, a failed "
    "browser publish can be re-run by hand from the Actions UI."
)
_GHWF_FILES = {
    ".github/workflows/docker-release.yml": "on: workflow_call\n",
    ".github/workflows/python-ci.yml": "on: workflow_call\n",
}


def test_scope_triage_repo_awareness_passes_ghwf_63f9(ctx_factory, tmp_path):
    """Regression: the 63f9 text on the ghwf board is in scope.

    The named ``docker-release.yml`` exists in the repo, and the
    "implement agent" mentions are provenance narrative, not the change.
    """
    ctx = ctx_factory()
    t = _ticket(ctx, title=_GHWF_63F9_TITLE, body=_GHWF_63F9_BODY)
    t.board_id = "robotsix-github-workflows"
    repo = _make_repo(tmp_path, _GHWF_FILES)

    out = RefineStage._run_scope_triage_repo_awareness_gate(
        ctx, t, _GHWF_63F9_BODY, _GHWF_63F9_TITLE, repo
    )
    assert out is None


def test_scope_triage_repo_awareness_narrative_vocabulary_is_neutral(
    ctx_factory, tmp_path
):
    """Without a named path, reporter narrative alone does not flag."""
    ctx = ctx_factory()
    title = "Add a push-retry input to the docker release workflow"
    body = (
        "Reported by the implement agent via report_issue. "
        "Add a retry input so transient registry failures are retried."
    )
    t = _ticket(ctx, title=title, body=body)
    repo = _make_repo(tmp_path, _GHWF_FILES)

    out = RefineStage._run_scope_triage_repo_awareness_gate(ctx, t, body, title, repo)
    assert out is None


def test_scope_triage_repo_awareness_flags_implement_prompt_on_ghwf(
    ctx_factory, tmp_path
):
    """A requested change to a mill stage on the ghwf board is still flagged."""
    ctx = ctx_factory()
    title = "change the implement stage prompt"
    body = "Change the implement stage prompt so it asks for smaller diffs."
    t = _ticket(ctx, title=title, body=body)
    t.board_id = "robotsix-github-workflows"
    repo = _make_repo(tmp_path, _GHWF_FILES)

    out = RefineStage._run_scope_triage_repo_awareness_gate(ctx, t, body, title, repo)
    assert out is not None
    assert out.next_state is State.DONE
    assert "implement stage" in out.note


def test_scope_triage_repo_awareness_parks_agent_filed_ticket(ctx_factory, tmp_path):
    """A wrong-board verdict on a non-user ticket parks for a human."""
    ctx = ctx_factory()
    title = "change the implement stage prompt"
    body = "Change the implement stage prompt so it asks for smaller diffs."
    t = _ticket(ctx, title=title, body=body, source=SourceKind.AGENT)
    t.board_id = "robotsix-github-workflows"
    repo = _make_repo(tmp_path, _GHWF_FILES)

    out = RefineStage._run_scope_triage_repo_awareness_gate(ctx, t, body, title, repo)
    assert out is not None
    assert out.next_state is State.HUMAN_ISSUE_APPROVAL
    assert "suspected board: robotsix-mill" in out.note


_CI_LOG_TAIL_BODY = (
    "The Publish Docker image workflow failed on main.\n\n"
    "Log tail:\n"
    "```\n"
    '"sender": {\n'
    '  "login": "robotsix-mill[bot]",\n'
    '  "html_url": "https://github.com/apps/robotsix-mill",\n'
    '  "type": "Bot"\n'
    "}\n"
    "```\n"
)


@pytest.mark.parametrize("source", [SourceKind.CI, SourceKind.USER])
def test_scope_triage_repo_awareness_ignores_ci_log_bot_login(
    ctx_factory, tmp_path, source
):
    """Regression: a CI log tail naming robotsix-mill[bot] is not a mis-route."""
    ctx = ctx_factory()
    title = "CI failure: Publish Docker image on main"
    t = _ticket(ctx, title=title, body=_CI_LOG_TAIL_BODY, source=source)
    t.board_id = "robotsix-memory"
    repo = _make_repo(tmp_path, {"src/game.py": "def play():\n    return 1\n"})

    out = RefineStage._run_scope_triage_repo_awareness_gate(
        ctx, t, _CI_LOG_TAIL_BODY, title, repo
    )
    assert out is None


def test_scope_triage_repo_awareness_still_rejects_non_ci_mill_concept(
    ctx_factory, tmp_path
):
    """A non-CI ticket really asking for a mill change is still rejected."""
    ctx = ctx_factory()
    title = "Tune robotsix-mill refine"
    body = "Change robotsix-mill so the ci_fix stage retries twice."
    t = _ticket(ctx, title=title, body=body)
    repo = _make_repo(tmp_path, {"src/game.py": "def play():\n    return 1\n"})

    out = RefineStage._run_scope_triage_repo_awareness_gate(ctx, t, body, title, repo)
    assert out is not None
    assert out.next_state is State.DONE
    assert "wrong board" in out.note


def test_doc_only_gate_mixed_code_and_docs_returns_none(ctx_factory):
    ctx = ctx_factory()
    body = "Update `docs/api.md` and fix `src/api.py` handler"
    t = _ticket(ctx, body=body)
    ws = ctx.service.workspace(t)

    out = RefineStage._run_doc_only_gate(ctx, t, body, t.title, ws, ctx.settings)
    assert out is None


# ===========================================================================
# 8. _run_standards_gate
# ===========================================================================

from robotsix_mill.stages.refine.helpers import STANDARDS_GATE_PREFIX


def _fleet_repo_config():
    from robotsix_mill.config import RepoConfig

    return RepoConfig(
        repo_id="robotsix-testrepo",
        board_id="test-board",
        langfuse_project_name="test",
        langfuse_public_key="pk-test",
        langfuse_secret_key="sk-test",
    )


def _classifier_result(**kw):
    from robotsix_mill.agents.pre_refine_classifier import PreRefineClassifierResult

    return PreRefineClassifierResult(**kw)


def _mock_classifier(monkeypatch, **kw):
    from robotsix_mill.agents import pre_refine_classifier

    calls: list = []

    def _run(**call_kw):
        calls.append(call_kw)
        return _classifier_result(**kw)

    monkeypatch.setattr(pre_refine_classifier, "run_pre_refine_classifier", _run)
    return calls


def _run_classifier_gate(ctx, t):
    ws = ctx.service.workspace(t)
    return RefineStage._run_pre_refine_classifier(
        ctx, t, _DEDUP_DRAFT, None, None, t.title, ws, ctx.settings, None
    )


def _run_classifier_gate_with_repo(ctx, t, repo_dir, draft):
    ws = ctx.service.workspace(t)
    return RefineStage._run_pre_refine_classifier(
        ctx, t, draft, repo_dir, None, t.title, ws, ctx.settings, None
    )


_VIOLATION_KW = {
    "standards_violation": True,
    "standards_standard": "distribution-packaging.md",
    "standards_reason": "asks to publish to npm; the standard mandates no registry publish step",
}


def test_standards_gate_disabled_returns_none(ctx_factory, monkeypatch):
    """standards_gate_enabled=False: a classifier violation claim is ignored."""
    ctx = ctx_factory(standards_gate_enabled=False, refine_triage_enabled="false")
    ctx.repo_config = _fleet_repo_config()
    t = _ticket(ctx, source="agent_check")
    _mock_classifier(monkeypatch, **_VIOLATION_KW)

    assert _run_classifier_gate(ctx, t) is None


def test_standards_gate_non_fleet_repo_returns_none(ctx_factory, monkeypatch):
    ctx = ctx_factory(refine_triage_enabled="false")  # test-repo: not fleet
    t = _ticket(ctx, source="agent_check")
    _mock_classifier(monkeypatch, **_VIOLATION_KW)

    assert _run_classifier_gate(ctx, t) is None


def test_standards_gate_user_authored_returns_none(ctx_factory, monkeypatch):
    """A USER-authored draft must never be standards-blocked."""
    ctx = ctx_factory(refine_triage_enabled="false")
    ctx.repo_config = _fleet_repo_config()
    t = _ticket(ctx)
    assert t.source == SourceKind.USER
    _mock_classifier(monkeypatch, **_VIOLATION_KW)

    assert _run_classifier_gate(ctx, t) is None


def test_standards_gate_violation_routes_to_human_issue_approval(
    ctx_factory, monkeypatch
):
    """A standards violation parks the ticket in human_issue_approval, not
    DONE — DONE is terminal and would silently discard an over-strict
    verdict (2026-08/09 incident: a fix ticket rejected for not restating
    a standard verbatim kept a board red for 11 days)."""
    ctx = ctx_factory(refine_triage_enabled="false")
    ctx.repo_config = _fleet_repo_config()
    t = _ticket(ctx, source="agent_check")
    _mock_classifier(monkeypatch, **_VIOLATION_KW)

    out = _run_classifier_gate(ctx, t)

    assert out is not None
    assert out.next_state is State.HUMAN_ISSUE_APPROVAL
    assert out.next_state is not State.DONE
    assert out.note.startswith(STANDARDS_GATE_PREFIX)
    assert "distribution-packaging.md" in out.note


def test_standards_gate_no_violation_returns_none(ctx_factory, monkeypatch):
    ctx = ctx_factory(refine_triage_enabled="false")
    ctx.repo_config = _fleet_repo_config()
    t = _ticket(ctx, source="agent_check")
    _mock_classifier(monkeypatch, standards_violation=False)

    assert _run_classifier_gate(ctx, t) is None


def test_standards_gate_check_raises_is_swallowed(ctx_factory, monkeypatch):
    """run_pre_refine_classifier degrades internally on failure; the gate
    treats the degraded REFINE/no-violation result as a pass-through."""
    ctx = ctx_factory(refine_triage_enabled="false")
    ctx.repo_config = _fleet_repo_config()
    t = _ticket(ctx, source="agent_check")
    _mock_classifier(
        monkeypatch,
        triage_decision="REFINE",
        triage_reason="classifier failed — proceeding with refine",
    )

    assert _run_classifier_gate(ctx, t) is None


def test_standards_gate_explicit_optout_returns_none(ctx_factory, monkeypatch):
    ctx = ctx_factory(refine_triage_enabled="false")
    repo_config = _fleet_repo_config()
    repo_config.follows_standards = False
    ctx.repo_config = repo_config
    t = _ticket(ctx, source="agent_check")
    _mock_classifier(monkeypatch, **_VIOLATION_KW)

    assert _run_classifier_gate(ctx, t) is None


# --- CI-lint parity false-positive override ------------------------------

_PARITY_SCRIPT = """\
CI_NAME_TO_TOOL = {
    "Docker Lint": "hadolint",
}

HOOK_TO_TOOL = {
    "hadolint": "hadolint",
}
"""

_PARITY_DRAFT = (
    "bump ci.yaml Docker Lint version to 2.17.0 so it matches the pre-commit "
    "hadolint rev"
)


def _write_parity_script(repo_dir):
    scripts = repo_dir / "scripts"
    scripts.mkdir(parents=True)
    (scripts / "verify_tool_parity.py").write_text(_PARITY_SCRIPT, encoding="utf-8")


def test_ci_lint_parity_false_positive_clears(ctx_factory, monkeypatch, tmp_path):
    """A 'no version parity check' verdict on a tool the repo's parity script
    covers is a false positive: the draft must fall through, not park."""
    _write_parity_script(tmp_path)
    ctx = ctx_factory(refine_triage_enabled="false")
    ctx.repo_config = _fleet_repo_config()
    t = _ticket(ctx, source="agent_check")
    _mock_classifier(
        monkeypatch,
        standards_violation=True,
        standards_standard="distribution-packaging.md",
        standards_reason="the total absence of a version parity check is the violation",
    )

    out = _run_classifier_gate_with_repo(ctx, t, tmp_path, _PARITY_DRAFT)

    assert out is None  # cleared; falls through the normal pipeline


def test_ci_lint_parity_genuine_violation_still_parks(
    ctx_factory, monkeypatch, tmp_path
):
    """A reason NOT matching the phrase set is unaffected by the override."""
    _write_parity_script(tmp_path)
    ctx = ctx_factory(refine_triage_enabled="false")
    ctx.repo_config = _fleet_repo_config()
    t = _ticket(ctx, source="agent_check")
    _mock_classifier(monkeypatch, **_VIOLATION_KW)  # "asks to publish to npm"

    out = _run_classifier_gate_with_repo(ctx, t, tmp_path, _PARITY_DRAFT)

    assert out is not None
    assert out.next_state is State.HUMAN_ISSUE_APPROVAL
    assert out.note.startswith(STANDARDS_GATE_PREFIX)
    assert "distribution-packaging.md" in out.note


def test_ci_lint_parity_unmapped_tool_still_parks(ctx_factory, monkeypatch, tmp_path):
    """A draft naming a tool genuinely absent from the parity script parks."""
    _write_parity_script(tmp_path)
    ctx = ctx_factory(refine_triage_enabled="false")
    ctx.repo_config = _fleet_repo_config()
    t = _ticket(ctx, source="agent_check")
    _mock_classifier(
        monkeypatch,
        standards_violation=True,
        standards_standard="distribution-packaging.md",
        standards_reason="no version parity check is the violation",
    )
    draft = "bump ci.yaml reuse version to 1.2.0 to match the tooling rev"

    out = _run_classifier_gate_with_repo(ctx, t, tmp_path, draft)

    assert out is not None
    assert out.next_state is State.HUMAN_ISSUE_APPROVAL
    assert out.note.startswith(STANDARDS_GATE_PREFIX)


def test_ci_lint_parity_missing_script_still_parks(ctx_factory, monkeypatch, tmp_path):
    """repo_dir without scripts/verify_tool_parity.py keeps the park."""
    ctx = ctx_factory(refine_triage_enabled="false")
    ctx.repo_config = _fleet_repo_config()
    t = _ticket(ctx, source="agent_check")
    _mock_classifier(
        monkeypatch,
        standards_violation=True,
        standards_standard="distribution-packaging.md",
        standards_reason="no version parity check is the violation",
    )

    out = _run_classifier_gate_with_repo(ctx, t, tmp_path, _PARITY_DRAFT)

    assert out is not None
    assert out.next_state is State.HUMAN_ISSUE_APPROVAL
    assert out.note.startswith(STANDARDS_GATE_PREFIX)


def test_ci_lint_parity_unparseable_script_still_parks(
    ctx_factory, monkeypatch, tmp_path
):
    """A parity script without the dict literals does not clear the verdict."""
    scripts = tmp_path / "scripts"
    scripts.mkdir(parents=True)
    (scripts / "verify_tool_parity.py").write_text(
        "def main():\n    pass\n", encoding="utf-8"
    )
    ctx = ctx_factory(refine_triage_enabled="false")
    ctx.repo_config = _fleet_repo_config()
    t = _ticket(ctx, source="agent_check")
    _mock_classifier(
        monkeypatch,
        standards_violation=True,
        standards_standard="distribution-packaging.md",
        standards_reason="no version parity check is the violation",
    )

    out = _run_classifier_gate_with_repo(ctx, t, tmp_path, _PARITY_DRAFT)

    assert out is not None
    assert out.next_state is State.HUMAN_ISSUE_APPROVAL
    assert out.note.startswith(STANDARDS_GATE_PREFIX)
