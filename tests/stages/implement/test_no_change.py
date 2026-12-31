"""Unit tests for the no-change contradiction detection module.

Exercises the standalone helpers in ``robotsix_mill.stages.implement._no_change``
— the empty-diff routing entrypoint ``_run_no_change_contradiction_check`` and
its classification / guarding helpers (``_classify_no_diff_reason``,
``_has_outstanding_review_directives``, ``_base_sha_tag``, ``_dotted_version``,
``_claims_change_handled_elsewhere``, ``_ci_fix_dependency_noop_diag``) — in
isolation with fake ``cls``, ``StageContext``, ``Ticket``,
``short_circuit_verify`` and ``git_ops`` collaborators.

These DONE-vs-BLOCKED decisions otherwise only surface far downstream as a
stage-level integration failure, so they get direct, branch-level coverage here.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from robotsix_mill.core.states import State
from robotsix_mill.stages.implement._no_change import (
    _base_sha_tag,
    _ci_fix_dependency_noop_diag,
    _claims_change_handled_elsewhere,
    _classify_no_diff_reason,
    _dotted_version,
    _has_outstanding_review_directives,
    _run_no_change_contradiction_check,
)
from robotsix_mill.stages.implement._shared import _SinglePassResult

# ---------------------------------------------------------------------------
# fakes / builders
# ---------------------------------------------------------------------------


class _FakeCls:
    """Stands in for the assembled ``ImplementStage`` mixin class."""

    def __init__(
        self,
        any_repo_has_changes=True,
        formatter_reverted=False,
        claimed_gitignored=(),
    ):
        self._any_has_changes = any_repo_has_changes
        self._fmt_reverted = formatter_reverted
        self._gitignored = list(claimed_gitignored)
        self.any_repo_calls = []
        self.finalize_calls = []

    def _any_repo_has_changes(self, repo_dir, extra_roots, target, **kw):
        self.any_repo_calls.append((repo_dir, extra_roots, target))
        return self._any_has_changes

    def _edits_formatter_reverted(self, repo_dir, new_messages):
        return self._fmt_reverted

    def _finalize(self, ctx, ticket, repo_dir, branch, summary, *, ok, **kw):
        self.finalize_calls.append((summary, ok))

    def _claimed_gitignored_edits(self, repo_dir, new_messages):
        return self._gitignored


class _FakeService:
    def __init__(self):
        self.notes = []

    def add_history_note(self, ticket_id, note):
        self.notes.append((ticket_id, note))


class _FakeTicket:
    def __init__(self, id="t-1", source="user", title="Add feature"):
        self.id = id
        self.source = source
        self.title = title


def _fake_ctx():
    return SimpleNamespace(
        settings=SimpleNamespace(forge_target_branch="main"),
        repo_config=SimpleNamespace(),
        service=_FakeService(),
    )


def _fake_short_circuit(**kw):
    defaults = {
        "analyze_pass_progress": lambda new_msgs: {"total": 3},
        "detect_edit_claim_contradiction": lambda **a: [],
        "cited_fix_unverified": lambda *a, **k: None,
        "claimed_edits_already_on_branch": lambda **a: False,
        "run_claimed_edited_paths": lambda new_msgs: [],
    }
    defaults.update(kw)
    return SimpleNamespace(**defaults)


def _fake_git_ops(**kw):
    defaults = {
        "has_changes": lambda repo_dir: False,
        "changed_source_files": lambda repo_dir, target: [],
    }
    defaults.update(kw)
    return SimpleNamespace(**defaults)


def _target_branch_for(settings, repo_config):
    return "main"


def _call(
    *,
    cls=None,
    ctx=None,
    ticket=None,
    repo_dir=None,
    branch="main",
    settings=None,
    summary="did things",
    spec_text="Add a feature",
    ref_files=None,
    new_msgs=b"",
    no_change_needed=False,
    no_change_rationale="",
    resuming=False,
    target="main",
    extra_roots=None,
    short_circuit_verify=None,
    git_ops=None,
    new_ic=None,
):
    return _run_no_change_contradiction_check(
        cls or _FakeCls(),
        ctx or _fake_ctx(),
        ticket or _FakeTicket(),
        repo_dir or Path("/fake/repo"),
        branch,
        settings or SimpleNamespace(),
        summary,
        spec_text,
        ref_files,
        new_msgs,
        no_change_needed,
        no_change_rationale,
        resuming,
        target,
        extra_roots,
        short_circuit_verify=_fake_short_circuit()
        if short_circuit_verify is None
        else short_circuit_verify,
        git_ops=_fake_git_ops() if git_ops is None else git_ops,
        target_branch_for=_target_branch_for,
        new_ic=new_ic,
    )


def _blocked(result: _SinglePassResult) -> tuple[State, str]:
    return result.outcome.next_state, result.outcome.note


# ---------------------------------------------------------------------------
# _run_no_change_contradiction_check — no_change_needed path
# ---------------------------------------------------------------------------


def test_edit_claim_contradiction_blocks():
    """Empty diff + no_change_needed + real edit calls + not formatter-reverted
    → BLOCKED (lost work), not a silent DONE."""
    cls = _FakeCls(any_repo_has_changes=False, formatter_reverted=False)
    ctx = _fake_ctx()
    sc = _fake_short_circuit(
        detect_edit_claim_contradiction=lambda **a: ["edit_file", "write_file"]
    )
    result = _call(
        cls=cls,
        ctx=ctx,
        no_change_needed=True,
        no_change_rationale="Files already correct.",
        short_circuit_verify=sc,
    )
    state, note = _blocked(result)
    assert state is State.BLOCKED
    assert "edit-claim contradiction" in note
    assert cls.finalize_calls and cls.finalize_calls[0][1] is False
    # the diagnostic was recorded
    assert any("[no-diff-diagnostic]" in n for _, n in ctx.service.notes)


def test_formatter_reverted_exempt_goes_done():
    """A confirmed formatter-reverted / redundant edit is a true no-op:
    edit-claim guard is skipped and the pass closes DONE."""
    cls = _FakeCls(any_repo_has_changes=False, formatter_reverted=True)
    sc = _fake_short_circuit(detect_edit_claim_contradiction=lambda **a: ["edit_file"])
    result = _call(
        cls=cls,
        no_change_needed=True,
        no_change_rationale="Files already correct.",
        short_circuit_verify=sc,
    )
    state, note = _blocked(result)
    assert state is State.DONE
    assert note.startswith("no change needed")
    assert cls.finalize_calls and cls.finalize_calls[0][1] is True


def test_spec_demands_code_change_blocks_no_change_needed():
    """no_change_needed with an empty diff directly contradicts a spec that
    mandates a non-empty diff → BLOCKED."""
    cls = _FakeCls(any_repo_has_changes=False)
    result = _call(
        cls=cls,
        no_change_needed=True,
        no_change_rationale="Nothing to do.",
        spec_text="This change must produce a non-empty diff.",
    )
    state, note = _blocked(result)
    assert state is State.BLOCKED
    assert "spec demands code change" in note
    assert cls.finalize_calls and cls.finalize_calls[0][1] is False


def test_outstanding_review_directives_block():
    """An open review directive + no_change_needed + empty diff → BLOCKED."""
    cls = _FakeCls(any_repo_has_changes=False)
    new_ic = SimpleNamespace(open_thread_ids={7}, feedback="[REVIEW add the nav entry")
    result = _call(
        cls=cls,
        no_change_needed=True,
        no_change_rationale="Already correct.",
        new_ic=new_ic,
    )
    state, note = _blocked(result)
    assert state is State.BLOCKED
    assert "review directives" in note


def test_ci_failure_ticket_blocks():
    """A CI-failure ticket (source == 'ci') must not close DONE on an empty
    diff while the workflow is not known to be green."""
    cls = _FakeCls(any_repo_has_changes=False)
    result = _call(
        cls=cls,
        ticket=_FakeTicket(source="ci", title="CI failure: test on main"),
        no_change_needed=True,
        no_change_rationale="Workflow config looks fine.",
    )
    state, note = _blocked(result)
    assert state is State.BLOCKED
    assert "CI-failure ticket" in note


def test_legitimate_no_change_needed_goes_done():
    """No contradiction anywhere → clean DONE."""
    cls = _FakeCls(any_repo_has_changes=False)
    result = _call(
        cls=cls,
        no_change_needed=True,
        no_change_rationale="Spec already satisfied by existing code.",
    )
    state, note = _blocked(result)
    assert state is State.DONE
    assert note.startswith("no change needed")
    assert cls.finalize_calls and cls.finalize_calls[0][1] is True


def test_deferred_to_children_blocks():
    """An empty diff whose rationale defers the deliverable to child tickets /
    an epic breakdown (or reports a sandbox/network block) must BLOCK rather
    than close DONE — the work was merely pushed elsewhere, not satisfied."""
    cls = _FakeCls(any_repo_has_changes=False)
    ctx = _fake_ctx()
    result = _call(
        cls=cls,
        ctx=ctx,
        no_change_needed=True,
        no_change_rationale="Deferred to a child-task breakdown; assets unreachable from the sandbox.",
    )
    state, note = _blocked(result)
    assert state is State.BLOCKED
    assert "follow-up" in note
    assert cls.finalize_calls and cls.finalize_calls[0][1] is False
    # the diagnostic text names the deferral and requires a concrete follow-up
    diag = cls.finalize_calls[0][0]
    assert "deferred" in diag
    assert "follow-up" in diag
    # the [no-diff-diagnostic] history note carries the deferral reason
    assert any(
        "[no-diff-diagnostic]" in n and "reason: deferred-to-children" in n
        for _, n in ctx.service.notes
    )


def test_legitimate_satisfied_still_done():
    """A genuinely satisfied spec (non-deferral rationale) must NOT be
    over-blocked by the deferral guard — it still closes DONE."""
    cls = _FakeCls(any_repo_has_changes=False)
    result = _call(
        cls=cls,
        no_change_needed=True,
        no_change_rationale="Spec already satisfied by existing code.",
    )
    state, note = _blocked(result)
    assert state is State.DONE
    assert note.startswith("no change needed")
    assert cls.finalize_calls and cls.finalize_calls[0][1] is True


# ---------------------------------------------------------------------------
# _run_no_change_contradiction_check — fresh-run path (no no_change_needed)
# ---------------------------------------------------------------------------


def test_fresh_run_spec_demands_code_change_blocks():
    cls = _FakeCls(any_repo_has_changes=False)
    result = _call(
        cls=cls,
        spec_text="must produce a non-empty diff",
    )
    state, note = _blocked(result)
    assert state is State.BLOCKED
    assert "spec demands code change" in note
    assert "fresh run" in note


def test_fresh_run_gitignored_edits_block():
    cls = _FakeCls(any_repo_has_changes=False, claimed_gitignored=("vendor/foo.txt",))
    result = _call(cls=cls)
    state, note = _blocked(result)
    assert state is State.BLOCKED
    assert "gitignored path" in note


def test_fresh_run_true_noop_goes_done():
    cls = _FakeCls(any_repo_has_changes=False)
    result = _call(cls=cls, summary="no file edits needed")
    state, note = _blocked(result)
    assert state is State.DONE
    assert note.startswith("already satisfied")
    assert cls.finalize_calls and cls.finalize_calls[0][1] is True


def test_empty_rationale_emits_diagnostic():
    """no_change_needed=True but an EMPTY rationale skips the no_change block;
    the pass falls through to the fresh-run path and still records the
    no-diff diagnostic."""
    cls = _FakeCls(any_repo_has_changes=False)
    ctx = _fake_ctx()
    result = _call(cls=cls, ctx=ctx, no_change_needed=True, no_change_rationale="")
    state, note = _blocked(result)
    assert state is State.DONE
    assert any("[no-diff-diagnostic]" in n for _, n in ctx.service.notes)


# ---------------------------------------------------------------------------
# _run_no_change_contradiction_check — repo-has-changes / resume paths
# ---------------------------------------------------------------------------


def test_resume_clean_ahead_returns_none():
    """Branch ahead of target with a clean working tree on a resume → None so
    the normal flow proceeds to review/deliver (WIP commits must land)."""
    cls = _FakeCls(any_repo_has_changes=True)
    result = _call(cls=cls, resuming=True)
    assert result is None


def test_resume_clean_ahead_edit_claim_blocks():
    """Resume-with-ahead, clean working tree, edit calls that did not land and
    are not already on the branch → BLOCKED (lost work)."""
    cls = _FakeCls(any_repo_has_changes=True, formatter_reverted=False)
    sc = _fake_short_circuit(
        detect_edit_claim_contradiction=lambda **a: ["edit_file"],
        claimed_edits_already_on_branch=lambda **a: False,
    )
    result = _call(
        cls=cls,
        resuming=True,
        summary="made edits",
        short_circuit_verify=sc,
    )
    state, note = _blocked(result)
    assert state is State.BLOCKED
    assert "resume-with-ahead" in note


# ---------------------------------------------------------------------------
# _classify_no_diff_reason
# ---------------------------------------------------------------------------


def _sc(total=None, edit_tools=()):
    return _fake_short_circuit(
        analyze_pass_progress=lambda new_msgs: (
            {"total": total} if total is not None else {}
        ),
        detect_edit_claim_contradiction=lambda **a: list(edit_tools),
    )


@pytest.mark.parametrize(
    ("total", "edit_tools", "no_change", "rationale", "expected"),
    [
        (0, [], False, "", "no-tool-calls"),
        (3, ["edit_file"], False, "", "no-file-changes"),
        (3, [], True, "Already satisfied.", "spec-already-satisfied"),
        (3, [], False, "", "no-file-changes"),
        (3, [], True, "", "no-file-changes"),  # empty rationale is not a claim
        # Deferral / sandbox-block rationales are classified as
        # deferred-to-children, not spec-already-satisfied.
        (3, [], True, "Deferred to a child-task breakdown.", "deferred-to-children"),
        (
            3,
            [],
            True,
            "Deferred to an epic breakdown; promote to epic.",
            "deferred-to-children",
        ),
        (
            3,
            [],
            True,
            "Work is blocked by the sandbox — no network access.",
            "deferred-to-children",
        ),
    ],
)
def test_classify_no_diff_reason(total, edit_tools, no_change, rationale, expected):
    assert (
        _classify_no_diff_reason(
            _sc(total=total, edit_tools=edit_tools),
            b"",
            no_change,
            rationale,
        )
        == expected
    )


def test_classify_no_diff_reason_swallows_exceptions():
    """Best-effort classification never raises, even if the seam explodes."""
    assert (
        _classify_no_diff_reason(
            _fake_short_circuit(
                analyze_pass_progress=lambda new_msgs: (_ for _ in ()).throw(
                    RuntimeError("boom")
                ),
                detect_edit_claim_contradiction=lambda **a: (_ for _ in ()).throw(
                    RuntimeError("boom")
                ),
            ),
            b"",
            False,
            "",
        )
        == "no-file-changes"
    )


# ---------------------------------------------------------------------------
# _has_outstanding_review_directives
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("new_ic", "expected"),
    [
        (None, False),
        (SimpleNamespace(open_thread_ids=None, feedback=None), False),
        (SimpleNamespace(open_thread_ids=set(), feedback="[REVIEW x"), False),
        (SimpleNamespace(open_thread_ids={1}, feedback="looks good"), False),
        (SimpleNamespace(open_thread_ids={1}, feedback="[REVIEW add the nav"), True),
    ],
)
def test_has_outstanding_review_directives(new_ic, expected):
    assert _has_outstanding_review_directives(new_ic) is expected


# ---------------------------------------------------------------------------
# _dotted_version
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("v", "expected"),
    [
        ("1.45.2", (1, 45, 2)),
        (" 1.2 ", (1, 2)),
        ("1.2.3.4", (1, 2, 3, 4)),
        ("abc", None),
        ("", None),
        ("1.2.x", None),
        ("v1.2.3", None),
    ],
)
def test_dotted_version(v, expected):
    assert _dotted_version(v) == expected


# ---------------------------------------------------------------------------
# _base_sha_tag
# ---------------------------------------------------------------------------


def test_base_sha_tag_none_repo():
    assert _base_sha_tag(None) == ""


def test_base_sha_tag_valid(monkeypatch):
    from robotsix_mill.scm.vcs import git_ops

    monkeypatch.setattr(git_ops, "head_sha", lambda repo_dir: "abcdef1234567890\n")
    assert _base_sha_tag(Path("/fake/repo")) == " (base abcdef123456)"


def test_base_sha_tag_invalid_sha(monkeypatch):
    from robotsix_mill.scm.vcs import git_ops

    monkeypatch.setattr(git_ops, "head_sha", lambda repo_dir: "not-a-sha")
    assert _base_sha_tag(Path("/fake/repo")) == ""


def test_base_sha_tag_head_sha_raises(monkeypatch):
    from robotsix_mill.scm.vcs import git_ops

    def _boom(repo_dir):
        raise RuntimeError("no git here")

    monkeypatch.setattr(git_ops, "head_sha", _boom)
    assert _base_sha_tag(Path("/fake/repo")) == ""


# ---------------------------------------------------------------------------
# _claims_change_handled_elsewhere
# ---------------------------------------------------------------------------


def test_claims_change_handled_elsewhere_positive():
    assert _claims_change_handled_elsewhere(
        "the failing change is handled by a dedicated ci_fix_dependency ticket"
    )


def test_claims_change_handled_elsewhere_negation_suppressed():
    """The standard spawned-spec ownership sentence must NOT count as
    self-delegation (it says the opposite)."""
    assert not _claims_change_handled_elsewhere(
        "Do not treat it as handled elsewhere. Perform the bump here.",
        "",
    )


def test_claims_change_handled_elsewhere_negative():
    assert not _claims_change_handled_elsewhere("no such phrasing anywhere", None)


# ---------------------------------------------------------------------------
# _ci_fix_dependency_noop_diag
# ---------------------------------------------------------------------------


def _write_lock(tmp_path, pkg, version):
    (tmp_path / "uv.lock").write_text(
        f'version = 1\n\n[[package]]\nname = "{pkg}"\nversion = "{version}"\n',
        encoding="utf-8",
    )


def test_ci_fix_dependency_noop_diag_not_dependency_ticket(tmp_path):
    ticket = _FakeTicket(source="user")
    assert _ci_fix_dependency_noop_diag(ticket, tmp_path, "x", "y") is None


def test_ci_fix_dependency_noop_diag_lock_resolves_is_none(tmp_path):
    _write_lock(tmp_path, "opentelemetry-api", "1.45.2")
    ticket = _FakeTicket(source="ci_fix_dependency")
    assert (
        _ci_fix_dependency_noop_diag(
            ticket,
            tmp_path,
            "bump opentelemetry-api to >=1.45.2 via `uv lock --upgrade-package opentelemetry-api`",
            "spec says handled elsewhere",
        )
        is None
    )


def test_ci_fix_dependency_noop_diag_lock_pins_old(tmp_path):
    _write_lock(tmp_path, "opentelemetry-api", "1.45.1")
    ticket = _FakeTicket(source="ci_fix_dependency")
    diag = _ci_fix_dependency_noop_diag(
        ticket,
        tmp_path,
        "bump opentelemetry-api to >=1.45.2 via `uv lock --upgrade-package opentelemetry-api`",
        "spec says handled elsewhere",
    )
    assert diag is not None
    assert "still pins the old version" in diag


def test_ci_fix_dependency_noop_diag_self_delegation(tmp_path):
    (tmp_path / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    ticket = _FakeTicket(source="ci_fix_dependency")
    diag = _ci_fix_dependency_noop_diag(
        ticket,
        tmp_path,
        "nothing to bump here",
        "the failing change is handled by a dedicated ci_fix_dependency ticket",
    )
    assert diag is not None
    assert "self-delegation" in diag
