"""Focused unit tests for ``src/robotsix_mill/stages/refine/helpers.py``.

These helpers were previously exercised only indirectly through the full
RefineStage integration tests, leaving state-routing, log-parsing, and
deploy-verification edge cases covered only incidentally. The tests here
drive each helper directly:

1. ``_spec_is_degenerate`` — empty/None/whitespace/placeholder specs
2. ``_rationale_claims_external_fix`` — external-fix claim detection
3. ``_resolve_next_state`` — success / gated / source / triage routing
4. ``_verify_cited_fix_at_head`` — commit-lookup edge cases
5. log-parsing helpers — ``_tail_file`` / ``_build_deployed_log_summary``
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from robotsix_mill.agents import refining
from robotsix_mill.agents.refining import AutoApproveResult
from robotsix_mill.core.states import State
from robotsix_mill.stages import refine as refine_module
from robotsix_mill.stages.refine.helpers import (
    _advisory_candidate_id,
    _strip_advisory_block,
    _triage_note_signals_wrong_repo,
    cited_sensitive_paths,
    operator_prerequisite_lines,
    ops_shape_marker,
    verify_claim,
    workflow_change_review_kind,
    workflow_diff_structural_kind,
    workflow_sensitive_disposition,
)
from robotsix_mill.stages.refine.spec_validation import (
    _count_distinct_backtick_paths,
    _draft_is_near_empty,
    _fast_path_scope_checks,
)

# ---------------------------------------------------------------------------
# _spec_is_degenerate
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "spec",
    [
        None,
        "",
        "   ",
        "\n\t  \n",
        "(see spec above)",
        "see the spec above",
        "as written above",
        "TBD",
        "todo",
        "...",  # only punctuation -> normalizes to empty
    ],
)
def test_spec_is_degenerate_true(spec):
    assert refine_module._spec_is_degenerate(spec) is True


def test_spec_is_degenerate_real_spec_false():
    spec = (
        "## Problem\nThe widget loader does not retry on transient 503s. "
        "Add a bounded exponential backoff with a max of three attempts."
    )
    assert refine_module._spec_is_degenerate(spec) is False


def test_spec_is_degenerate_long_string_never_matches():
    # A >120-char string is presumed to be a real spec even if it would
    # otherwise contain a placeholder phrase.
    spec = "see spec above " * 20  # well over 120 chars
    assert len(spec) > 120
    assert refine_module._spec_is_degenerate(spec) is False


# ---------------------------------------------------------------------------
# _rationale_claims_external_fix
# ---------------------------------------------------------------------------


def test_rationale_empty_false():
    assert refine_module._rationale_claims_external_fix("") is False
    assert refine_module._rationale_claims_external_fix("   ") is False


@pytest.mark.parametrize(
    "rationale",
    [
        "This was already implemented in a sibling ticket.",
        "Closing as a duplicate of an earlier ticket.",
        "The change was already merged last week.",
        "They shipped the fix in another PR.",
    ],
)
def test_rationale_external_fix_phrase_fires(rationale):
    assert refine_module._rationale_claims_external_fix(rationale) is True


def test_rationale_ref_plus_verb_fires():
    # Commit SHA + resolved verb co-occurrence (no canned phrase).
    assert (
        refine_module._rationale_claims_external_fix("Fixed in commit deadbeef.")
        is True
    )
    assert (
        refine_module._rationale_claims_external_fix(
            "The change was landed in abc1234 during the migration."
        )
        is True
    )
    # PR / MR number reference + resolved verb co-occurrence.
    assert (
        refine_module._rationale_claims_external_fix(
            "Fixed by PR #1386 — uv copied into the base stage…"
        )
        is True
    )
    assert (
        refine_module._rationale_claims_external_fix("Addressed by #42 last week.")
        is True
    )
    assert refine_module._rationale_claims_external_fix("Merged in MR !15.") is True


def test_rationale_ref_without_verb_does_not_fire():
    assert (
        refine_module._rationale_claims_external_fix(
            "See ticket 20260101T000000Z for background context."
        )
        is False
    )
    assert (
        refine_module._rationale_claims_external_fix(
            "See PR #1234 for background context."
        )
        is False
    )


def test_rationale_false_positive_marker_suppresses_fuzzy_rule():
    # Marker suppresses the ref+verb co-occurrence rule -> keeps closing DONE.
    assert (
        refine_module._rationale_claims_external_fix(
            "The reported function does not exist; nothing was fixed in deadbeef."
        )
        is False
    )


def test_rationale_info_only_marker_suppresses_fuzzy_rule():
    assert (
        refine_module._rationale_claims_external_fix(
            "This is information-only: documenting why deadbeef resolved it."
        )
        is False
    )


# ---------------------------------------------------------------------------
# _resolve_next_state
# ---------------------------------------------------------------------------


def _ctx(require_approval=True):
    return SimpleNamespace(
        settings=SimpleNamespace(
            require_approval=require_approval,
        )
    )


def test_resolve_next_state_no_approval_required():
    state, note = refine_module._resolve_next_state(
        _ctx(require_approval=False), "## Problem\nReal spec", "t1"
    )
    assert state is State.READY
    assert note is None


def test_resolve_next_state_degenerate_spec_gated():
    state, note = refine_module._resolve_next_state(_ctx(), "(see spec above)", "t1")
    assert state is State.BLOCKED
    assert note == "refine produced no spec"


def test_resolve_next_state_no_approval_required_with_auto_approve():
    """When require_approval=False, the response is always READY (auto-approve
    is always-on, but the whole gate is skipped when require_approval is off)."""
    state, note = refine_module._resolve_next_state(
        _ctx(require_approval=False), "## Problem\nA genuine, real spec body", "t1"
    )
    assert state is State.READY


def test_resolve_next_state_deterministic_source():
    state, note = refine_module._resolve_next_state(
        _ctx(),
        "## Problem\nA genuine, real spec body",
        "t1",
        source="test_gap",
    )
    assert state is State.READY
    assert note is not None
    assert "auto-approve: APPROVE" in note
    assert "test_gap" in note


@pytest.mark.parametrize(
    "spec",
    [
        (
            "> [!warning] Unverified premise: robotsix-ui v1.1.0 has a "
            "vanilla.js asset (unverifiable in the sandbox)"
        ),
        (
            "Refine could not confirm the premise. [!warning] Unverified "
            "premise: tag v1.1.0 resolves to a commit with uploads."
        ),
        ("We proceed assuming the CLI exists, but with an unverified premise marker."),
    ],
)
def test_resolve_next_state_unverified_premise_routes_to_human(spec):
    """A spec carrying an ``Unverified premise`` warning must never be
    auto-approved — even for a deterministic source — because the
    deliverable rests on an external, unpinned resource that was not
    verified.  Route to human review so the premise gets a live check
    or an explicit confirm before the ticket proceeds."""
    state, note = refine_module._resolve_next_state(
        _ctx(),
        spec,
        "t1",
        source="audit",  # deterministic source — the gate must override it
    )
    assert state is State.HUMAN_ISSUE_APPROVAL
    assert note is not None and "unverified external-premise" in note


def test_resolve_next_state_unverified_premise_marker_helper():
    assert refine_module._spec_has_unverified_premise(
        "> [!warning] Unverified premise: release has no assets"
    )
    assert not refine_module._spec_has_unverified_premise(
        "## Problem\nA genuine, real spec body"
    )
    assert not refine_module._spec_has_unverified_premise(None)


def test_resolve_next_state_never_regates_operator_approved_ticket(monkeypatch):
    """A ticket whose history already holds human_issue_approval → ready
    (e.g. re-refined after a dependency unblock) is never re-gated."""

    def _boom(**kw):
        raise AssertionError("triage must not run for an approved ticket")

    monkeypatch.setattr(refining, "triage_auto_approve", _boom)
    events = [
        SimpleNamespace(state=State.DRAFT),
        SimpleNamespace(state=State.HUMAN_ISSUE_APPROVAL),
        SimpleNamespace(state=State.READY),
        SimpleNamespace(state=State.BLOCKED),
        SimpleNamespace(state=State.DRAFT),
    ]
    ctx = _ctx()
    ctx.service = SimpleNamespace(history=lambda tid: events)
    state, note = refine_module._resolve_next_state(
        ctx, "## Problem\nA genuine, real spec body", "t1"
    )
    assert state is State.READY
    assert note is not None and "operator already approved" in note


def test_resolve_next_state_triage_approve(monkeypatch):
    monkeypatch.setattr(
        refining,
        "triage_auto_approve",
        lambda *, settings, spec, **kw: AutoApproveResult(
            decision="APPROVE", reason="no design decision"
        ),
    )
    state, note = refine_module._resolve_next_state(
        _ctx(),
        "## Problem\nA genuine, real spec body",
        "t1",
    )
    assert state is State.READY
    assert note == "auto-approve: APPROVE — no design decision"


def test_resolve_next_state_triage_needs_approval(monkeypatch):
    monkeypatch.setattr(
        refining,
        "triage_auto_approve",
        lambda *, settings, spec, **kw: AutoApproveResult(
            decision="NEEDS_APPROVAL", reason="design decision present"
        ),
    )
    state, note = refine_module._resolve_next_state(
        _ctx(),
        "## Problem\nA genuine, real spec body",
        "t1",
    )
    assert state is State.HUMAN_ISSUE_APPROVAL
    assert note == "auto-approve: NEEDS_APPROVAL — design decision present"


def test_resolve_next_state_triage_error_falls_back(monkeypatch):
    def _boom(*, settings, spec, **kw):
        raise RuntimeError("triage exploded")

    monkeypatch.setattr(refining, "triage_auto_approve", _boom)
    state, note = refine_module._resolve_next_state(
        _ctx(),
        "## Problem\nA genuine, real spec body",
        "t1",
    )
    assert state is State.HUMAN_ISSUE_APPROVAL
    assert note == "auto-approve: triage failed — falling back to human approval"


# ---------------------------------------------------------------------------
# _resolve_next_state — triage_note rejection gate
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("pattern", refine_module._TRIAGE_REJECTION_PATTERNS)
def test_suspicious_pattern_defers_to_classifier(pattern, monkeypatch):
    """A suspicious pattern suppresses the deterministic shortcut.

    It must NOT decide by itself: these are substrings of free-form LLM
    prose where the same phrase means opposite things ("the test file
    does not exist" is the work to do; "'mail-ingester' does not exist"
    is an ungrounded premise). Deciding on the substring rejected healthy
    tickets into HUMAN_ISSUE_APPROVAL, which has no automated stage and
    nothing that closes it, so they piled up for days.
    """
    monkeypatch.setattr(
        refining,
        "triage_auto_approve",
        lambda *, settings, spec, **kw: AutoApproveResult(
            decision="NEEDS_APPROVAL", reason="classifier says so"
        ),
    )
    triage_note = f"SKIP: the entire gap assertion is {pattern}"
    state, note = refine_module._resolve_next_state(
        _ctx(),
        "## Problem\nA genuine, real spec body",
        "t1",
        source="test_gap",  # deterministic source — shortcut must be skipped
        triage_note=triage_note,
    )
    assert state is State.HUMAN_ISSUE_APPROVAL
    if _triage_note_signals_wrong_repo(triage_note):
        # Wrong-repo hard gate fires before the classifier.
        assert "wrong-repository signal" in (note or "")
    else:
        assert "classifier says so" in (note or "")


def test_suspicious_pattern_still_reaches_ready_when_classifier_approves(monkeypatch):
    """A healthy ticket whose note merely *contains* the phrase proceeds.

    Verbatim from a live false positive: a test-coverage ticket whose
    triage said "Grounding is confirmed — the source file exists, the
    test file does not exist". The old gate rejected it on "does not
    exist"; the module is real and the ticket was valid.
    """
    monkeypatch.setattr(
        refining,
        "triage_auto_approve",
        lambda *, settings, spec, **kw: AutoApproveResult(
            decision="APPROVE", reason="grounded, no design decision"
        ),
    )
    state, note = refine_module._resolve_next_state(
        _ctx(),
        "## Problem\nA genuine, real spec body",
        "t1",
        source="audit",
        triage_note=(
            "Grounding is confirmed — the source file exists, the test "
            "file does not exist, and no existing test covers this module."
        ),
    )
    assert state is State.READY
    assert "APPROVE" in (note or "")


def test_resolve_next_state_triage_note_clean_passes():
    """A triage note with no rejection signal does NOT block auto-approve."""
    state, note = refine_module._resolve_next_state(
        _ctx(),
        "## Problem\nA genuine, real spec body",
        "t1",
        source="audit",
        triage_note="spec is already precise and implementation-ready",
    )
    assert state is State.READY
    assert note is not None
    assert "APPROVE" in note


def test_resolve_next_state_triage_note_none_passes():
    """triage_note=None (default) behaves identically to before."""
    state, note = refine_module._resolve_next_state(
        _ctx(),
        "## Problem\nA genuine, real spec body",
        "t1",
        source="audit",
        triage_note=None,
    )
    assert state is State.READY
    assert note is not None
    assert "APPROVE" in note


# ---------------------------------------------------------------------------
# _verify_cited_fix_at_head
# ---------------------------------------------------------------------------


def _git(repo: Path, *args):
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    )


def _init_repo(repo: Path):
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "Test")


def _commit(repo: Path, name: str, content: str) -> str:
    (repo / name).write_text(content)
    _git(repo, "add", name)
    _git(repo, "commit", "-q", "-m", f"add {name}")
    return _git(repo, "rev-parse", "HEAD").stdout.strip()


def test_verify_cited_fix_no_repo_dir():
    assert refine_module._verify_cited_fix_at_head(None, "fixed in deadbeef") is False


def test_verify_cited_fix_no_sha(tmp_path):
    repo = tmp_path / "repo"
    _init_repo(repo)
    assert refine_module._verify_cited_fix_at_head(repo, "no commit hash here") is False


def test_verify_cited_fix_ancestor_true(tmp_path):
    repo = tmp_path / "repo"
    _init_repo(repo)
    sha = _commit(repo, "a.txt", "hello")
    # Make the commit an ancestor of origin/main.
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    assert refine_module._verify_cited_fix_at_head(repo, f"fixed in {sha}") is True


def test_verify_cited_fix_unknown_sha_false(tmp_path):
    repo = tmp_path / "repo"
    _init_repo(repo)
    _commit(repo, "a.txt", "hello")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    # A well-formed but non-existent SHA -> not a commit object.
    assert (
        refine_module._verify_cited_fix_at_head(repo, "fixed in abcdef0123456") is False
    )


def test_verify_cited_fix_not_ancestor_false(tmp_path):
    repo = tmp_path / "repo"
    _init_repo(repo)
    base = _commit(repo, "a.txt", "hello")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    # A later commit not reachable from origin/main.
    later = _commit(repo, "b.txt", "world")
    assert later != base
    assert refine_module._verify_cited_fix_at_head(repo, f"fixed in {later}") is False


# ---------------------------------------------------------------------------
# _tail_file
# ---------------------------------------------------------------------------


def test_tail_file_returns_last_lines(tmp_path):
    f = tmp_path / "log.txt"
    f.write_text("\n".join(f"line{i}" for i in range(1, 11)) + "\n")
    assert refine_module._tail_file(f, 3) == "line8\nline9\nline10"


def test_tail_file_fewer_lines_than_max(tmp_path):
    f = tmp_path / "log.txt"
    f.write_text("only\n")
    assert refine_module._tail_file(f, 100) == "only"


def test_tail_file_missing_returns_empty(tmp_path):
    assert refine_module._tail_file(tmp_path / "nope.log", 5) == ""


# ---------------------------------------------------------------------------
# _build_deployed_log_summary
# ---------------------------------------------------------------------------


def test_build_summary_missing_folder():
    out = refine_module._build_deployed_log_summary(
        Path("/definitely/not/here"), "/configured/path"
    )
    assert "folder could not be listed" in out
    assert "/configured/path" in out


def test_build_summary_empty_folder(tmp_path):
    out = refine_module._build_deployed_log_summary(tmp_path, "/configured/path")
    assert "folder is empty" in out


def test_build_summary_lists_file_with_preview(tmp_path):
    (tmp_path / "app.log").write_text("first\nsecond\nthird\n")
    out = refine_module._build_deployed_log_summary(tmp_path, "/configured/path")
    assert "/configured/path" in out
    assert "`app.log`" in out
    # Tail preview is included for a small text-safe file.
    assert "third" in out


def test_build_summary_truncates_entry_list(tmp_path):
    # 25 entries -> only 20 listed, plus a "… and 5 more entries" note.
    for i in range(25):
        (tmp_path / f"f{i:02d}.log").write_text("x\n")
    out = refine_module._build_deployed_log_summary(tmp_path, "/configured/path")
    assert "… and 5 more entries" in out


# ---------------------------------------------------------------------------
# _AUTO_APPROVE_SOURCES — module-level constant and deterministic routing
# ---------------------------------------------------------------------------


def test_auto_approve_sources_is_module_level_constant():
    """_AUTO_APPROVE_SOURCES is importable from refine_module, is a set,
    and contains exactly the eight expected source strings."""
    sources = refine_module._AUTO_APPROVE_SOURCES
    assert isinstance(sources, set)
    expected = {
        "test_gap",
        "audit",
        "agent_check",
        "bc_check",
        "completeness_check",
        "module_curator",
        "copy_paste",
        "config_standard",
    }
    assert sources == expected


def test_auto_approve_sources_resolve_next_state_deterministic():
    """For every source in _AUTO_APPROVE_SOURCES, _resolve_next_state
    returns State.READY and an APPROVE note when require_approval=True
    and require_approval=True — guarding against accidental value drift."""
    for source in refine_module._AUTO_APPROVE_SOURCES:
        state, note = refine_module._resolve_next_state(
            _ctx(),
            "## Problem\nA genuine, real spec body",
            "t1",
            source=source,
        )
        assert state is State.READY, f"source={source!r} unexpected state {state}"
        assert note is not None and "APPROVE" in note, (
            f"source={source!r} note missing APPROVE: {note!r}"
        )


# ---------------------------------------------------------------------------
# _draft_has_complete_spec
# ---------------------------------------------------------------------------


def test_draft_has_complete_spec_true_problem_plus_scope():
    draft = "## Problem\n\nThe widget does not retry on 503.\n\n## Scope\n\nAdd retry logic to loader.py.\n\n## Acceptance criteria\n\n- Retries up to 3 times.\n"
    assert refine_module._draft_has_complete_spec(draft) is True


def test_draft_has_complete_spec_true_problem_plus_acceptance_criteria():
    draft = "## Problem\n\nThe widget does not retry on 503.\n\n## Acceptance criteria\n\n- Retries up to 3 times.\n"
    assert refine_module._draft_has_complete_spec(draft) is True


def test_draft_has_complete_spec_true_problem_plus_acceptance():
    draft = "## Problem\n\nThe widget does not retry on 503.\n\n## Acceptance\n\n- Retries up to 3 times.\n"
    assert refine_module._draft_has_complete_spec(draft) is True


def test_draft_has_complete_spec_true_different_heading_levels():
    draft = "# Problem\n\n## Some detail\n\n### Scope\n\nFix it.\n"
    assert refine_module._draft_has_complete_spec(draft) is True


def test_draft_has_complete_spec_true_leading_whitespace():
    draft = "  ## Problem\n\n   ## Scope\n\nFix it.\n"
    assert refine_module._draft_has_complete_spec(draft) is True


def test_draft_has_complete_spec_false_only_problem():
    draft = (
        "## Problem\n\nThe widget does not retry on 503.\n\nWe should look into this."
    )
    assert refine_module._draft_has_complete_spec(draft) is False


def test_draft_has_complete_spec_false_raw_error_dump():
    draft = (
        "============================= FAILURES =============================\n"
        "FAILED tests/test_x.py::test_foo - AssertionError: expected 1 got 2\n"
        "========================= short test summary ========================\n"
        "FAILED tests/test_x.py::test_foo\n"
    )
    assert refine_module._draft_has_complete_spec(draft) is False


def test_draft_has_complete_spec_false_empty():
    assert refine_module._draft_has_complete_spec("") is False


def test_draft_has_complete_spec_false_whitespace():
    assert refine_module._draft_has_complete_spec("   \n\t  ") is False


def test_draft_has_complete_spec_false_prose_not_headings():
    draft = "The problem is that the scope is unclear and the acceptance criteria are not defined."
    assert refine_module._draft_has_complete_spec(draft) is False


def test_draft_has_complete_spec_false_heading_in_code_block():
    draft = "Here is a code block:\n\n```\n## Problem\n## Scope\n```\n\nBut no real headings."
    # Headings inside code blocks are NOT real headings in Markdown, but the
    # heuristic is deliberately simple — line-anchored regex only.  These
    # would match as headings.  Document the limitation: a CI ticket with
    # headings inside a fenced code block would be admitted to the fast-path.
    # This is acceptable: the bounded auto-approve classifier still runs as
    # a safety gate, and the cost win from skipping the refine LLM
    # outweighs the false-positive risk from this edge case.
    assert refine_module._draft_has_complete_spec(draft) is True


def test_draft_has_complete_spec_case_insensitive():
    draft = "## problem\n\n## scope\n\nFix it.\n"
    assert refine_module._draft_has_complete_spec(draft) is True


def test_draft_has_complete_spec_importable_from_refine_module():
    """_draft_has_complete_spec is re-exported from the refine package."""
    from robotsix_mill.stages.refine import _draft_has_complete_spec

    assert callable(_draft_has_complete_spec)
    assert _draft_has_complete_spec("## Problem\n\n## Scope\n\nx") is True


# ---------------------------------------------------------------------------
# _advisory_candidate_id / _strip_advisory_block
# ---------------------------------------------------------------------------


def test_advisory_candidate_id_extracts_candidate_id():
    text = (
        "> [!warning] Possible duplicate of 20260622T151555Z-foo-bar-d95e "
        "('Some ticket title') — matched on file path `src/foo.py`\n"
        ">\n"
        "> _Advisory flag from draft-intake pre-refine dedup; "
        "verify and close as duplicate during refine if confirmed._\n"
        "\n"
        "## Problem\n\nThe real draft body starts here.\n"
    )
    assert _advisory_candidate_id(text) == "20260622T151555Z-foo-bar-d95e"


def test_advisory_candidate_id_no_advisory_returns_none():
    assert _advisory_candidate_id("## Problem\nJust a normal draft body.") is None


def test_advisory_candidate_id_empty_text_returns_none():
    assert _advisory_candidate_id("") is None


def test_advisory_candidate_id_non_dedup_warning_block():
    """A [!warning] block without 'Possible duplicate of' returns None."""
    text = (
        "> [!warning] This is some other warning\n"
        ">\n"
        "> Just a warning, not a dedup advisory.\n"
        "\n"
        "## Problem\nReal body.\n"
    )
    assert _advisory_candidate_id(text) is None


def test_strip_advisory_block_removes_advisory():
    body = "## Problem\n\nThe real draft body.\n"
    text = (
        "> [!warning] Possible duplicate of 20260622T151555Z-foo-bar-d95e "
        "('Some ticket title') — matched on file path `src/foo.py`\n"
        ">\n"
        "> _Advisory flag from draft-intake pre-refine dedup; "
        "verify and close as duplicate during refine if confirmed._\n"
        "\n"
    ) + body
    assert _strip_advisory_block(text) == body


def test_strip_advisory_block_no_advisory_noop():
    text = "## Problem\nJust a normal draft body."
    assert _strip_advisory_block(text) == text


def test_strip_advisory_block_empty_text():
    assert _strip_advisory_block("") == ""


def test_strip_advisory_block_non_dedup_warning_left_intact():
    """A [!warning] block without 'Possible duplicate of' is NOT stripped."""
    text = (
        "> [!warning] This is some other warning\n"
        ">\n"
        "> Just a warning.\n"
        "\n"
        "## Problem\nReal body.\n"
    )
    assert _strip_advisory_block(text) == text


def test_strip_advisory_block_anchor_not_in_leading_block():
    """'Possible duplicate of' appears later in the body but not in the
    leading blockquote — the advisory strip is a no-op."""
    text = (
        "> [!warning] Some unrelated warning block\n"
        ">\n"
        "> This is not a dedup advisory.\n"
        "\n"
        "Now the phrase Possible duplicate of 20260622T... appears in prose.\n"
    )
    assert _strip_advisory_block(text) == text


def test_strip_advisory_block_idempotent():
    """Stripping an already-stripped body is a no-op."""
    body = "## Problem\nThe real body.\n"
    assert _strip_advisory_block(body) == body
    assert _strip_advisory_block(_strip_advisory_block(body)) == body


# ---------------------------------------------------------------------------
# verify_claim
# ---------------------------------------------------------------------------


def test_verify_claim_no_repo_dir_returns_true():
    """No repo to verify against — allow (best-effort)."""
    assert verify_claim("fixed in PR #346", ["ci.yml"], None) is True


def test_verify_claim_no_target_files_returns_true():
    """No target files — nothing to verify, allow."""
    assert verify_claim("fixed in PR #346", [], Path("/tmp/does-not-exist")) is True


def test_verify_claim_no_pr_or_sha_returns_true():
    """No concrete reference in the claim — nothing to verify."""
    assert (
        verify_claim(
            "this was already resolved", ["ci.yml"], Path("/tmp/does-not-exist")
        )
        is True
    )


def test_verify_claim_pr_confirmed(tmp_path):
    """A PR reference whose merge commit touches the target file → True."""
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "config", "user.email", "t@example.com"], check=True
    )
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
    (repo / "ci.yml").write_text("name: CI\n")
    subprocess.run(["git", "-C", str(repo), "add", "ci.yml"], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "commit", "-q", "-m", "Merge PR #346: fix CI"],
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(repo), "update-ref", "refs/remotes/origin/main", "HEAD"],
        check=True,
    )

    assert verify_claim("fixed in PR #346", ["ci.yml"], repo) is True


def test_verify_claim_pr_not_touching_target_file(tmp_path):
    """A PR whose merge commit does NOT touch the target file → False."""
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "config", "user.email", "t@example.com"], check=True
    )
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
    (repo / "README.md").write_text("hello\n")
    subprocess.run(["git", "-C", str(repo), "add", "README.md"], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "commit", "-q", "-m", "Merge PR #346: update docs"],
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(repo), "update-ref", "refs/remotes/origin/main", "HEAD"],
        check=True,
    )

    assert verify_claim("fixed in PR #346", ["ci.yml"], repo) is False


def test_verify_claim_commit_sha_confirmed(tmp_path):
    """A commit SHA that touches the target file → True."""
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "config", "user.email", "t@example.com"], check=True
    )
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
    (repo / "ci.yml").write_text("name: CI\n")
    subprocess.run(["git", "-C", str(repo), "add", "ci.yml"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "fix CI"], check=True)
    sha = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    subprocess.run(
        ["git", "-C", str(repo), "update-ref", "refs/remotes/origin/main", "HEAD"],
        check=True,
    )

    assert verify_claim(f"fixed in {sha}", ["ci.yml"], repo) is True


def test_verify_claim_commit_sha_not_touching_target(tmp_path):
    """A commit SHA that does NOT touch the target file → False."""
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "config", "user.email", "t@example.com"], check=True
    )
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
    (repo / "README.md").write_text("hello\n")
    subprocess.run(["git", "-C", str(repo), "add", "README.md"], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "commit", "-q", "-m", "update docs"], check=True
    )
    sha = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    subprocess.run(
        ["git", "-C", str(repo), "update-ref", "refs/remotes/origin/main", "HEAD"],
        check=True,
    )

    assert verify_claim(f"fixed in {sha}", ["ci.yml"], repo) is False


def test_verify_claim_external_fix_phrase_with_recent_commit(tmp_path):
    """External-fix phrase with a recent commit touching target → True."""
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "config", "user.email", "t@example.com"], check=True
    )
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
    (repo / "ci.yml").write_text("name: CI\n")
    subprocess.run(["git", "-C", str(repo), "add", "ci.yml"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "fix CI"], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "update-ref", "refs/remotes/origin/main", "HEAD"],
        check=True,
    )

    assert verify_claim("this was already fixed at HEAD", ["ci.yml"], repo) is True


def test_verify_claim_external_fix_phrase_no_recent_commit(tmp_path):
    """External-fix phrase but no recent commit touches target → False."""
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "config", "user.email", "t@example.com"], check=True
    )
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
    # Create a commit that does NOT touch ci.yml so origin/main can exist.
    (repo / "README.md").write_text("hello\n")
    subprocess.run(["git", "-C", str(repo), "add", "README.md"], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "commit", "-q", "-m", "initial"], check=True
    )
    subprocess.run(
        ["git", "-C", str(repo), "update-ref", "refs/remotes/origin/main", "HEAD"],
        check=True,
    )

    assert verify_claim("this was already fixed at HEAD", ["ci.yml"], repo) is False


def test_verify_claim_multiple_targets_one_matches(tmp_path):
    """One target file matches → True even if others don't."""
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "config", "user.email", "t@example.com"], check=True
    )
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
    (repo / "ci.yml").write_text("name: CI\n")
    subprocess.run(["git", "-C", str(repo), "add", "ci.yml"], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "commit", "-q", "-m", "Merge PR #346: fix CI"],
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(repo), "update-ref", "refs/remotes/origin/main", "HEAD"],
        check=True,
    )

    assert (
        verify_claim("fixed in PR #346", ["ci.yml", "other.yml", "README.md"], repo)
        is True
    )


def test_verify_claim_importable_from_refine_module():
    """verify_claim is re-exported from the refine package for monkeypatch targets."""
    from robotsix_mill.stages.refine import verify_claim as vc

    assert callable(vc)
    assert vc("no refs here", [], Path("/tmp/does-not-exist")) is True


# ---------------------------------------------------------------------------
# _is_doc_only_change
# ---------------------------------------------------------------------------


class TestIsDocOnlyChange:
    """Tests for the :func:`_is_doc_only_change` heuristic."""

    def test_docs_dir_only(self):
        draft = "Update `docs/guide.md` and `docs/foo/bar.md`"
        assert refine_module._is_doc_only_change(draft) is True

    def test_md_files(self):
        draft = "Fix a typo in `README.md` and `CHANGELOG.md`"
        assert refine_module._is_doc_only_change(draft) is True

    def test_docs_and_md_mixed(self):
        draft = "Add `docs/new-page.md` and update `CONTRIBUTING.md`"
        assert refine_module._is_doc_only_change(draft) is True

    def test_py_file_not_doc_only(self):
        draft = "Fix `src/robotsix_mill/core.py` import"
        assert refine_module._is_doc_only_change(draft) is False

    def test_js_file_not_doc_only(self):
        draft = "Update `src/static/board.js` event handler"
        assert refine_module._is_doc_only_change(draft) is False

    def test_ts_file_not_doc_only(self):
        draft = "Refactor `src/app/main.ts`"
        assert refine_module._is_doc_only_change(draft) is False

    def test_yaml_file_not_doc_only(self):
        draft = "Change `config/settings.yaml` defaults"
        assert refine_module._is_doc_only_change(draft) is False

    def test_yml_file_not_doc_only(self):
        draft = "Update `.github/workflows/ci.yml`"
        assert refine_module._is_doc_only_change(draft) is False

    def test_mixed_code_and_docs_not_doc_only(self):
        draft = "Update `docs/guide.md` and `src/main.py`"
        assert refine_module._is_doc_only_change(draft) is False

    def test_no_file_paths_not_doc_only(self):
        draft = "Fix the bug in the widget loader"
        assert refine_module._is_doc_only_change(draft) is False

    def test_empty_draft_not_doc_only(self):
        assert refine_module._is_doc_only_change("") is False

    def test_title_included_in_check(self):
        draft = "Update the thing"
        title = "Fix `docs/setup.md` instructions"
        assert refine_module._is_doc_only_change(draft, title=title) is True

    def test_title_with_code_file_not_doc_only(self):
        draft = "Update the thing"
        title = "Fix `src/core.py` import"
        assert refine_module._is_doc_only_change(draft, title=title) is False

    def test_changelog_md_is_doc_only(self):
        draft = "Update `CHANGELOG.md` with release notes"
        assert refine_module._is_doc_only_change(draft) is True

    def test_unknown_extension_not_doc_only(self):
        draft = "Update `assets/logo.png`"
        assert refine_module._is_doc_only_change(draft) is False


# ---------------------------------------------------------------------------
# _draft_is_near_empty
# ---------------------------------------------------------------------------


class TestDraftIsNearEmpty:
    def test_empty_string(self):
        assert _draft_is_near_empty("") is True

    def test_none(self):
        assert _draft_is_near_empty(None) is True

    def test_whitespace_only(self):
        assert _draft_is_near_empty("   \n  \t  ") is True

    def test_very_short_under_threshold(self):
        assert _draft_is_near_empty("Fix bug") is True

    def test_just_over_threshold(self):
        # 50 chars — at the default threshold boundary
        draft = "Rename `old_func` to `new_func` in `src/foo/bar.py`."
        assert len(draft) == 52
        assert _draft_is_near_empty(draft) is False

    def test_strips_markdown_headings(self):
        # After stripping headings, content is under threshold
        draft = "## Problem\n\nx\n\n## Scope\n\ny"
        assert _draft_is_near_empty(draft) is True

    def test_strips_code_fences(self):
        draft = "```python\nprint('hello')\n```\n\nfix bug"
        assert _draft_is_near_empty(draft) is True

    def test_long_draft_passes(self):
        draft = "This is a substantial draft with enough content. " * 5
        assert _draft_is_near_empty(draft) is False

    def test_custom_threshold(self):
        assert _draft_is_near_empty("short", min_chars=10) is True
        assert _draft_is_near_empty("short", min_chars=3) is False


# ---------------------------------------------------------------------------
# _count_distinct_backtick_paths
# ---------------------------------------------------------------------------


class TestCountDistinctBacktickPaths:
    def test_no_paths(self):
        assert _count_distinct_backtick_paths("just some text") == 0

    def test_single_path(self):
        assert _count_distinct_backtick_paths("Edit `src/foo.py` please") == 1

    def test_multiple_distinct_paths(self):
        draft = "Edit `src/foo.py`, `tests/test_foo.py`, and `docs/readme.md`"
        assert _count_distinct_backtick_paths(draft) == 3

    def test_duplicate_paths_counted_once(self):
        draft = "Edit `src/foo.py` and then check `src/foo.py` again"
        assert _count_distinct_backtick_paths(draft) == 1

    def test_non_path_backticks_ignored(self):
        draft = "Run `pytest` and edit `src/foo.py`"
        assert _count_distinct_backtick_paths(draft) == 1


# ---------------------------------------------------------------------------
# _fast_path_scope_checks
# ---------------------------------------------------------------------------


class TestFastPathScopeChecks:
    def test_empty_draft_fails_emptiness(self):
        checks = _fast_path_scope_checks("")
        assert isinstance(checks["empty"], str)
        assert checks["empty"].startswith("fail:")

    def test_short_draft_fails_emptiness(self):
        checks = _fast_path_scope_checks("tiny")
        assert isinstance(checks["empty"], str)
        assert checks["empty"].startswith("fail:")

    def test_adequate_draft_passes_emptiness(self):
        checks = _fast_path_scope_checks(
            "Rename `old_func` to `new_func` in `src/foo/bar.py`."
        )
        assert checks["empty"] == "pass"

    def test_few_files_passes_scope(self):
        checks = _fast_path_scope_checks(
            "Edit `src/a.py`, `src/b.py`, `tests/test_c.py` — "
            "a focused change with enough descriptive content to pass the "
            "near-empty threshold comfortably."
        )
        assert isinstance(checks["scope"], str)
        assert checks["scope"].startswith("pass")

    def test_many_files_fails_scope(self):
        paths = " ".join(f"`src/file_{i}.py`" for i in range(10))
        checks = _fast_path_scope_checks(
            f"Multi-file refactor touching many modules: {paths}. "
            "This is a large change with enough descriptive text to pass "
            "the near-empty threshold."
        )
        assert isinstance(checks["scope"], str)
        assert checks["scope"].startswith("fail:")
        assert "10 distinct file paths" in checks["scope"]


# ---------------------------------------------------------------------------
# NO_CHANGE reasons must not self-reject
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "reason",
    [
        "The deliverable already exists in the working tree; no change is needed",
        "All five deliverables are already in place — no code change is needed",
        "The key is already present in config; no changes needed",
    ],
)
def test_no_change_reason_would_self_reject_if_forwarded(reason):
    """A NO_CHANGE reason matches the suspicion patterns verbatim.

    This is why the NO_CHANGE→implement route must not forward its own
    reason as ``triage_note``: the route's premise ("this is already
    done") is exactly what the patterns scan for, so forwarding it would
    make every already-done ticket permanently suspicious and pay a
    classifier call to re-litigate a question refine has already
    answered.
    """
    lowered = reason.lower()
    assert any(p in lowered for p in refine_module._TRIAGE_REJECTION_PATTERNS)


def test_no_change_route_does_not_forward_triage_note():
    """The NO_CHANGE→implement branch must not pass ``triage_note``.

    Guards the fix at its source: if a future edit re-adds
    ``triage_note=triage.reason`` on that branch, every already-done
    ticket silently starts parking for human approval again.
    """
    import inspect

    from robotsix_mill.stages.refine import _triage

    src = inspect.getsource(_triage)
    marker = 'f"triage NO_CHANGE — routing to implement: {short_reason}"'
    assert marker in src, "NO_CHANGE→implement branch not found"
    # Inspect the call that emits that note, up to its closing paren.
    tail = src.split(marker, 1)[1].split(")", 1)[0]
    assert "triage_note" not in tail, (
        "NO_CHANGE→implement must not forward triage_note — its reason "
        "matches _TRIAGE_REJECTION_PATTERNS and self-rejects"
    )


# ---------------------------------------------------------------------------
# prior-SKIP replay must not carry the old routing verdict
# ---------------------------------------------------------------------------


def test_prior_skip_replay_strips_the_appended_routing_verdict():
    """Replaying a prior SKIP must keep only the triage's own reasoning.

    The stored note also carries the routing verdict appended to it
    (" | auto-approve: …"). Replaying that verbatim rewrote it into the
    new history entry — where it reads as a fresh decision — and fed it
    back in as ``triage_note``, so an obsolete verdict re-derived itself
    on every pass and the ticket could never be re-judged. Live, 11
    tickets kept replaying an "auto-approve: REJECTED" suffix produced
    by a gate that no longer exists.
    """
    import inspect

    from robotsix_mill.stages.refine import _triage

    src = inspect.getsource(_triage)
    assert 'prior_reason.split(" | auto-approve:", 1)[0]' in src, (
        "prior-SKIP replay must strip the appended auto-approve verdict"
    )


@pytest.mark.parametrize(
    "stored,expected",
    [
        (
            "reason text | auto-approve: REJECTED — triage note contains x",
            "reason text",
        ),
        ("reason text | auto-approve: APPROVE — fine", "reason text"),
        (
            "reason text with no verdict appended",
            "reason text with no verdict appended",
        ),
    ],
)
def test_prior_skip_reason_split_semantics(stored, expected):
    """The split keeps the reasoning and drops any appended verdict."""
    assert stored.split(" | auto-approve:", 1)[0].strip() == expected


# ---------------------------------------------------------------------------
# ops_shape_marker
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Run the acceptance batch: POST /api/batch/jobs with 20 games.",
        "Fetch state via GET /api/board/cards after the run.",
        "delete /API/jobs/123",  # case-insensitive verb + path
        "Execute the batch against the deployed service.",
        "Re-run on an environment with adequate memory.",
        "Requires a high-memory host to complete without OOM.",
    ],
)
def test_ops_shape_marker_hits(text):
    """Each ops-shape pattern matches and returns a non-empty marker."""
    marker = ops_shape_marker(text)
    assert marker is not None
    assert marker in text or marker.lower() in text.lower()


@pytest.mark.parametrize(
    "text",
    [
        "Rename `old_func` to `new_func` in `src/foo/bar.py`.",
        "Add a mypy annotation to the config loader and update the docstring.",
        "Refactor the deployment pipeline module to reduce duplication.",
        "",
    ],
)
def test_ops_shape_marker_misses_plain_code_prose(text):
    """Plain code-change prose returns None — no false positive."""
    assert ops_shape_marker(text) is None


# ---------------------------------------------------------------------------
# operator_prerequisite_lines / cited_sensitive_paths
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "1. Operator confirms the PHP version. Do not guess it.",
        "Repo owner enables the toggle.",
        "Enable it under Settings → Security.",
        "Change the PHP version in the OVH control panel.",
        "(a settings change, not a file change)",
        "the PVR toggle is on (checked in repo settings).",
    ],
)
def test_operator_prerequisite_lines_hits(text):
    assert operator_prerequisite_lines(f"intro\n{text}\noutro") == [text]


@pytest.mark.parametrize(
    "text",
    [
        "Rename `old_func` to `new_func` in `src/foo/bar.py`.",
        "Add a `Settings` field to the config model.",
        "",
    ],
)
def test_operator_prerequisite_lines_misses_plain_code_prose(text):
    assert operator_prerequisite_lines(text) == []


def test_cited_sensitive_paths_matches_workflow_globs():
    globs = [".github/workflows/**", ".env*"]
    reason = (
        "Modifies CI.\n- `.github/workflows/ci.yml` (lint)\n"
        "- `.github/workflows/deploy.yml`.\n- `composer.json`"
    )
    assert cited_sensitive_paths(reason, globs) == [
        (".github/workflows/ci.yml", ".github/workflows/**"),
        (".github/workflows/deploy.yml", ".github/workflows/**"),
    ]
    assert cited_sensitive_paths("Mechanical rename in `src/a.py`.", globs) == []


def test_workflow_change_review_kind_approves_additive_ci_changes():
    """The four robotsix-ui stalls + other additive CI/config changes must
    classify as additive (auto-approve-safe)."""
    additive = [
        # #1: raising the Python floor 3.9->3.10 + adding a 3.10/3.12 matrix
        "raising the Python floor 3.9\u21923.10 (and adding a 3.10/3.12 CI matrix)",
        # #2: relocating Python tests out of the shipped wheel
        "relocating Python tests out of the shipped wheel",
        # #3: replacing the hand-rolled python job with the shared python-ci reusable
        "replacing the hand-rolled python job with the shared python-ci reusable",
        # #4: adding an npm ecosystem block to dependabot.yml
        "adding an `npm` ecosystem block to dependabot.yml",
        "add a .prettierignore and an extend-select lint table",
        "pin the reusable workflow to a SHA",
        "add python-version: ['3.10', '3.12'] to the matrix",
        # ci_fix deterministic link-flake remediation: a per-URL --exclude
        # appended to the linkcheck job's existing exclusion list.  A real
        # diff carries the justification comment AND the --exclude line.
        "-            --exclude '^https://www\\.rfc-editor\\.org/rfc/rfc9110$' \\",
        (
            "-            # flaky external host (https://slsa.dev) — ci_fix "
            "linkcheck exclude\n"
            "-            --exclude '^https://slsa\\.dev/$' \\"
        ),
    ]
    for text in additive:
        assert workflow_change_review_kind(text) == "additive", repr(text)


def test_workflow_change_review_kind_fails_closed_on_destructive():
    """Permissions/token scope, secrets, required checks, deploy/release
    targets and reusable-workflow removal must classify destructive."""
    destructive = [
        "bump python-version and set permissions: write-all",
        "pass GITHUB_TOKEN and secrets.MY_TOKEN to the deploy job",
        "add a required status check on the merge gate",
        "introduce an environment: production deploy step",
        "-    uses: org/.github/workflows/security.yml@<sha>",
        "remove the shared codeql reusable call",
        # An additive per-URL --exclude does NOT mask a destructive construct
        # in the same diff — destructive patterns are matched first.
        (
            "-            --exclude '^https://www\\.rfc-editor\\.org/rfc/rfc9110$' \\\n"
            "-            permissions: write-all"
        ),
    ]
    for text in destructive:
        assert workflow_change_review_kind(text) == "destructive", repr(text)


def test_workflow_change_review_kind_ambiguous_defaults_fail_closed():
    assert workflow_change_review_kind("tweak the workflow slightly") == "ambiguous"
    assert workflow_change_review_kind("") == "ambiguous"


def test_workflow_change_review_kind_version_pin_only_diff_approves():
    """A deterministic version-pin bump in a lint matrix — e.g. the
    shellcheck 0.11.0->0.12.0 / markdownlint 0.50.0->0.50.1 CI drift
    (robotsix-mill PR #202) — must auto-approve.  The fuzzy keyword regex
    misses bare ``version:`` keys (it needs an ``X-version:`` suffix) and
    non-arrow diff lines; the deterministic pin-only proof catches them."""
    diff = (
        "diff --git a/.github/workflows/ci.yaml b/.github/workflows/ci.yaml\n"
        "index a1b2c3d..e4f5a6b 100644\n"
        "--- a/.github/workflows/ci.yaml\n"
        "+++ b/.github/workflows/ci.yaml\n"
        "@@ -40,12 +40,12 @@ jobs:\n"
        "    matrix:\n"
        "      include:\n"
        "        - name: shellcheck\n"
        '-          version: "0.11.0"\n'
        '+          version: "0.12.0"\n'
        "        - name: markdownlint\n"
        '-          version: "0.50.0"\n'
        '+          version: "0.50.1"\n'
    )
    assert workflow_change_review_kind(diff) == "additive"
    # A pre-commit ``rev:`` SHA pin is equally additive.
    precommit = (
        "diff --git a/.pre-commit-config.yaml b/.pre-commit-config.yaml\n"
        "--- a/.pre-commit-config.yaml\n"
        "+++ b/.pre-commit-config.yaml\n"
        "@@ -20,7 +20,7 @@ repos:\n"
        "  - repo: https://github.com/astral-sh/ruff-pre-commit\n"
        "-    rev: v0.9.0\n"
        "+    rev: 86a722f2938c1dda343bbf8d3c5989613cbf1794\n"
    )
    assert workflow_change_review_kind(precommit) == "additive"


def test_workflow_change_review_kind_version_pin_only_rejects_structure():
    """The pin-only proof must fail closed the moment ANY changed line is
    not a version/rev string-literal pin — a permissions flip or a runner
    selection change next to a version bump is not provably additive."""
    permissions = (
        "diff --git a/.github/workflows/ci.yaml b/.github/workflows/ci.yaml\n"
        "--- a/.github/workflows/ci.yaml\n"
        "+++ b/.github/workflows/ci.yaml\n"
        "@@ -40,9 +40,9 @@ jobs:\n"
        '-          version: "0.11.0"\n'
        '+          version: "0.12.0"\n'
        "    permissions:\n"
        "-      contents: read\n"
        "+      contents: write\n"
    )
    assert workflow_change_review_kind(permissions) in ("destructive", "ambiguous")
    # A runner-selection change next to a version bump is ambiguous (not
    # caught by a destructive keyword, but rejected by the pin-only proof).
    runner = (
        "diff --git a/.github/workflows/ci.yaml b/.github/workflows/ci.yaml\n"
        "--- a/.github/workflows/ci.yaml\n"
        "+++ b/.github/workflows/ci.yaml\n"
        "@@ -40,9 +40,9 @@ jobs:\n"
        "    runs-on:\n"
        "-      - ubuntu-latest\n"
        "+      - windows-latest\n"
        '-          version: "0.11.0"\n'
        '+          version: "0.12.0"\n'
    )
    assert workflow_change_review_kind(runner) == "ambiguous"


def test_workflow_change_review_kind_adds_with_input_to_existing_reusable():
    """Adding/removing key/value inputs inside an unchanged ``with:`` block
    of an existing ``uses:`` reusable call is additive config-enable work
    — the observed robotsix-memory false-positive (ticket
    20261121T235956Z) where a neighboring ``permissions:`` context line
    misclassified it as destructive."""
    diff = (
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
        "      security-events: write # SARIF upload from the reusable workflow\n"
    )
    assert workflow_change_review_kind(diff) == "additive"
    # Removing an input from the same block is equally additive.
    removed = diff.replace(
        "+      dockerfiles: Dockerfile\n", "-      dockerfiles: Dockerfile\n"
    )
    assert workflow_change_review_kind(removed) == "additive"


def test_workflow_change_review_kind_diff_context_lines_never_classify():
    """A ``permissions:``/``secrets:`` line that only appears as unchanged
    git-diff context must not count as a destructive change."""
    diff = (
        "diff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml\n"
        "--- a/.github/workflows/ci.yml\n"
        "+++ b/.github/workflows/ci.yml\n"
        "@@ -31,7 +31,8 @@ jobs:\n"
        "    with:\n"
        "      run-actionlint: true\n"
        "+      audit-sarif: true\n"
        "    permissions:\n"
        "      contents: read\n"
        "      security-events: write\n"
    )
    assert workflow_change_review_kind(diff) == "additive"


def test_workflow_change_review_kind_diff_structural_changes_fail_closed():
    """Diff hunks that touch workflow structure stay fail-closed even when
    they also carry with-block inputs."""
    # A permissions-scope change (value flip under an unchanged
    # ``permissions:`` block) is not provably additive.
    permissions = (
        "diff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml\n"
        "--- a/.github/workflows/ci.yml\n"
        "+++ b/.github/workflows/ci.yml\n"
        "@@ -31,7 +31,8 @@ jobs:\n"
        "    with:\n"
        "      run-actionlint: true\n"
        "    permissions:\n"
        "-      contents: read\n"
        "+      contents: write\n"
    )
    assert workflow_change_review_kind(permissions) in ("destructive", "ambiguous")
    # A removed reusable-workflow call is destructive.
    removed = (
        "diff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml\n"
        "--- a/.github/workflows/ci.yml\n"
        "+++ b/.github/workflows/ci.yml\n"
        "@@ -31,7 +31,6 @@ jobs:\n"
        "-    uses: org/.github/workflows/lint-workflows.yml@"
        "86a722f2938c1dda343bbf8d3c5989613cbf1794 # v1.5.0\n"
        "    with:\n"
        "      run-actionlint: true\n"
    )
    assert workflow_change_review_kind(removed) == "destructive"
    # A new job with deploy/env structure is destructive.
    new_job = (
        "diff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml\n"
        "--- a/.github/workflows/ci.yml\n"
        "+++ b/.github/workflows/ci.yml\n"
        "@@ -10,0 +11,6 @@\n"
        "+  deploy:\n"
        "+    runs-on: ubuntu-latest\n"
        "+    environment: production\n"
        "+    steps:\n"
        "+      - run: ./deploy.sh\n"
    )
    assert workflow_change_review_kind(new_job) == "destructive"


def test_workflow_change_review_kind_secret_with_input_is_destructive():
    """A with-block input that references a secret still fails closed."""
    diff = (
        "diff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml\n"
        "--- a/.github/workflows/ci.yml\n"
        "+++ b/.github/workflows/ci.yml\n"
        "@@ -31,7 +31,8 @@ jobs:\n"
        "    with:\n"
        "      run-actionlint: true\n"
        "+      token: ${{ secrets.GH_TOKEN }}\n"
    )
    assert workflow_change_review_kind(diff) == "destructive"


def test_workflow_sensitive_disposition_additive_workflow_only_approves():
    sens = [(".github/workflows/ci.yml", ".github/workflows/**")]
    assert workflow_sensitive_disposition(
        sens, "Bump python-version 3.9 to 3.10 and add a matrix"
    ) == ("approve", "additive/config-only workflow change")


def test_workflow_sensitive_disposition_fails_closed():
    sens = [(".github/workflows/ci.yml", ".github/workflows/**")]
    # Destructive workflow change → fail closed.
    assert (
        workflow_sensitive_disposition(sens, "add permissions: write-all")[0]
        == "fail_closed"
    )
    # Ambiguous workflow change → fail closed.
    assert (
        workflow_sensitive_disposition(sens, "tweak the workflow")[0] == "fail_closed"
    )
    # Non-workflow sensitive glob (secrets / .env) → always fail closed,
    # even when the change itself is additive.
    assert (
        workflow_sensitive_disposition(
            [(".env", ".env*")], "Bump python-version 3.9 to 3.10"
        )[0]
        == "fail_closed"
    )


def test_workflow_diff_structural_kind_additive_step_and_list_entry():
    """Adding a new step to a job or a new template-group list entry is
    purely additive/config-only — the structural YAML check approves it
    even though the keyword regex cannot."""
    # New coverage-floor step appended to the phpunit job.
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
    assert workflow_diff_structural_kind(before, after) == "additive"
    # Extending a lang-parity template-group list (new array entry).
    before = "language:\n  - python\n  - js\n"
    after = "language:\n  - python\n  - js\n  - go\n"
    assert workflow_diff_structural_kind(before, after) == "additive"
    # A brand-new workflow file is additive.
    assert workflow_diff_structural_kind("", "name: lint\non: [push]\n") == "additive"


def test_workflow_diff_structural_kind_refuses_removals_and_weakening():
    """A deleted step/job, a deleted file, or a loosened scalar (`run:` /
    `if:` / timeout) is NOT purely additive — it fails closed."""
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
    assert workflow_diff_structural_kind(before, after) == "ambiguous"
    # File deleted → destructive.
    assert workflow_diff_structural_kind(before, "") == "destructive"
    # A loosened run check (scalar change) → ambiguous, not additive.
    assert (
        workflow_diff_structural_kind(
            "steps:\n  - run: vendor/bin/phpunit --coverage-min 80\n",
            "steps:\n  - run: echo skip\n",
        )
        == "ambiguous"
    )
    # Unparseable YAML → ambiguous.
    assert workflow_diff_structural_kind("a: [unclosed", "a: []") == "ambiguous"
    # Nothing cited → no disposition.
    assert workflow_sensitive_disposition([], "Bump python-version") == ("none", "")
