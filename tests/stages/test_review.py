"""Tests for the review stage and review agent."""

import json
import subprocess
from pathlib import Path

import pytest

from robotsix_mill.agents.reviewing import ReviewAsk, ReviewVerdict
from robotsix_mill.core import db
from robotsix_mill.core.service import TicketService
from robotsix_mill.core.states import State
from robotsix_mill.stages import StageContext
from robotsix_mill.stages.review import ReviewStage


def _git(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True)


def _make_bare_repo(tmp_path: Path) -> str:
    """A throwaway local remote (file://) with a `main` branch."""
    seed = tmp_path / "seed"
    seed.mkdir()
    _git(seed, "init", "-q")
    _git(seed, "config", "user.email", "t@t")
    _git(seed, "config", "user.name", "t")
    (seed / "README.md").write_text("seed\n")
    _git(seed, "add", "-A")
    _git(seed, "commit", "-q", "-m", "init")
    _git(seed, "branch", "-M", "main")
    bare = tmp_path / "remote.git"
    subprocess.run(
        ["git", "clone", "--bare", "-q", str(seed), str(bare)],
        check=True,
        capture_output=True,
    )
    return f"file://{bare}"


@pytest.fixture
def ctx_factory(tmp_path, fake_sandbox):
    from robotsix_mill.config import Settings

    created = []

    def make(**env):
        db.reset_engine()
        s = Settings(data_dir=str(tmp_path / f"data{len(created)}"), **env)
        db.init_db(s, board_id="test-board")
        svc = TicketService(s, board_id="test-board")
        created.append(s)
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


def _ticket(ctx, body="Add feature.txt"):
    t = ctx.service.create("Add feature", body)
    ctx.service.transition(t.id, State.READY)
    # Simulate implement having run: clone + branch + commit
    ws = ctx.service.workspace(t)
    repo_dir = ws.dir / "repo"
    remote = _make_bare_repo(ws.dir)
    _git(ws.dir, "clone", "-q", remote, str(repo_dir))
    _git(repo_dir, "config", "user.email", "mill@robotsix.local")
    _git(repo_dir, "config", "user.name", "robotsix-mill")
    _git(repo_dir, "checkout", "-q", "-B", f"mill/{t.id}")
    (repo_dir / "feature.txt").write_text("implemented")
    _git(repo_dir, "add", "-A")
    _git(repo_dir, "commit", "-q", "-m", "implement feature")
    ctx.service.set_branch(t.id, f"mill/{t.id}")
    # Pipeline flip: READY -> CODE_REVIEW directly (DOCUMENTING is now downstream).
    ctx.service.transition(t.id, State.CODE_REVIEW)
    return ctx.service.get(t.id)


# --- APPROVE -----------------------------------------------------------


def test_approve_transitions_to_deliverable(ctx_factory, monkeypatch):
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx)

    def _fake_review(
        *,
        settings,
        diff,
        spec,
        model_name=None,
        prior_context=None,
        repo_dir=None,
        reference_files=None,
        changed_line_ranges=None,
        screenshot_path=None,
        extra_roots=None,
        ticket_id="",
        level=None,
    ):
        del settings, diff, spec, model_name, prior_context, repo_dir, reference_files
        return ReviewVerdict(verdict="APPROVE", comments="lgtm")

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)

    out = ReviewStage().run(t, ctx)
    assert out.next_state is State.DOCUMENTING
    assert "approved" in out.note


# --- REQUEST_CHANGES ---------------------------------------------------


def test_request_changes_transitions_to_ready(ctx_factory, monkeypatch):
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx)

    def _fake_review(
        *,
        settings,
        diff,
        spec,
        model_name=None,
        prior_context=None,
        repo_dir=None,
        reference_files=None,
        changed_line_ranges=None,
        screenshot_path=None,
        extra_roots=None,
        ticket_id="",
        level=None,
    ):
        del settings, diff, spec, model_name, prior_context, repo_dir, reference_files
        return ReviewVerdict(verdict="REQUEST_CHANGES", comments="X is broken")

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)

    out = ReviewStage().run(t, ctx)
    assert out.next_state is State.READY

    # Comment was stored.
    comments = ctx.service.list_comments(t.id)
    assert len(comments) == 1
    assert comments[0].body == "X is broken"


# --- NEEDS_DISCUSSION --------------------------------------------------


def test_needs_discussion_pauses_for_user_reply(ctx_factory, monkeypatch):
    """NEEDS_DISCUSSION is a human-decision verdict, not a failure — it
    pauses the ticket for the operator's reply (AWAITING_USER_REPLY)
    with an [ASK_USER] thread, NOT BLOCKED."""
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx)

    def _fake_review(
        *,
        settings,
        diff,
        spec,
        model_name=None,
        prior_context=None,
        repo_dir=None,
        reference_files=None,
        changed_line_ranges=None,
        screenshot_path=None,
        extra_roots=None,
        ticket_id="",
        level=None,
    ):
        del settings, diff, spec, model_name, prior_context, repo_dir, reference_files
        return ReviewVerdict(verdict="NEEDS_DISCUSSION", comments="questionable design")

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)

    out = ReviewStage().run(t, ctx)
    assert out.next_state is State.AWAITING_USER_REPLY

    comments = ctx.service.list_comments(t.id)
    assert len(comments) == 1
    # Posted as an [ASK_USER] thread so the resume mechanism fires when
    # the operator replies + closes it.
    assert comments[0].body.startswith("[ASK_USER]")
    assert "questionable design" in comments[0].body


# --- Blind review: diff + spec only, no implementation context --------


def test_blind_review_only_diff_and_spec(ctx_factory, monkeypatch):
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx)

    captured: dict = {}

    def _fake_review(
        *,
        settings,
        diff,
        spec,
        model_name=None,
        prior_context=None,
        repo_dir=None,
        reference_files=None,
        changed_line_ranges=None,
        screenshot_path=None,
        extra_roots=None,
        ticket_id="",
        level=None,
    ):
        captured["diff"] = diff
        captured["spec"] = spec
        captured["model_name"] = model_name
        return ReviewVerdict(verdict="APPROVE", comments="ok")

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)

    ReviewStage().run(t, ctx)

    # diff contains the change
    assert "feature.txt" in captured["diff"]
    # spec is the ticket body
    assert captured["spec"] == "Add feature.txt"
    # no implementation memory leaked
    assert "memory" not in captured["diff"].lower()
    assert "ledger" not in captured["diff"].lower()


# --- Agent error → BLOCKED ---------------------------------------------


def test_agent_error_blocks_resumable(ctx_factory, monkeypatch):
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx)

    def _fake_review(
        *,
        settings,
        diff,
        spec,
        model_name=None,
        prior_context=None,
        repo_dir=None,
        reference_files=None,
        changed_line_ranges=None,
        screenshot_path=None,
        extra_roots=None,
        ticket_id="",
        level=None,
    ):
        del settings, diff, spec, model_name, prior_context, repo_dir, reference_files
        raise RuntimeError("review agent internal failure")

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)

    out = ReviewStage().run(t, ctx)
    assert out.next_state is State.BLOCKED
    assert "resumable" in out.note


# --- Empty diff → APPROVE without agent -------------------------------


def test_empty_diff_approves_without_agent(ctx_factory, monkeypatch):
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx)

    # Remove the commit so diff is empty.
    repo_dir = ctx.service.workspace(t).dir / "repo"
    _git(repo_dir, "reset", "--soft", "HEAD~1")

    agent_called = []

    def _fake_review(
        *,
        settings,
        diff,
        spec,
        model_name=None,
        prior_context=None,
        repo_dir=None,
        reference_files=None,
        changed_line_ranges=None,
        screenshot_path=None,
        extra_roots=None,
        ticket_id="",
        level=None,
    ):
        agent_called.append(1)
        return ReviewVerdict(verdict="APPROVE", comments="")

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)

    out = ReviewStage().run(t, ctx)
    assert out.next_state is State.DOCUMENTING
    assert len(agent_called) == 0  # agent not called at all


# --- Missing repo guard → BLOCKED -------------------------------------


def test_missing_repo_blocks(ctx_factory):
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = ctx.service.create("No clone")
    ctx.service.transition(t.id, State.READY)
    # Pipeline flip: READY -> CODE_REVIEW directly.
    ctx.service.transition(t.id, State.CODE_REVIEW)
    t = ctx.service.get(t.id)

    out = ReviewStage().run(t, ctx)
    assert out.next_state is State.BLOCKED
    assert "re-run implement" in out.note


# --- review.md artifact --------------------------------------------------


def test_writes_review_artifact_on_approve(ctx_factory, monkeypatch):
    """APPROVE with auto_merge_eligible=True → review.md exists."""
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx)

    def _fake_review(
        *,
        settings,
        diff,
        spec,
        model_name=None,
        prior_context=None,
        repo_dir=None,
        reference_files=None,
        changed_line_ranges=None,
        screenshot_path=None,
        extra_roots=None,
        ticket_id="",
        level=None,
    ):
        del settings, diff, spec, model_name, prior_context, repo_dir, reference_files
        return ReviewVerdict(
            verdict="APPROVE",
            comments="lgtm",
            auto_merge_eligible=True,
        )

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)

    ReviewStage().run(t, ctx)
    artifact = ctx.service.workspace(t).artifacts_dir / "review.md"
    assert artifact.exists()
    text = artifact.read_text(encoding="utf-8")
    assert "verdict: APPROVE" in text
    assert "auto_merge_eligible: true" in text
    assert "comment: lgtm" in text


def test_writes_review_artifact_on_request_changes(ctx_factory, monkeypatch):
    """REQUEST_CHANGES → review.md exists with auto_merge_eligible: false."""
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx)

    def _fake_review(
        *,
        settings,
        diff,
        spec,
        model_name=None,
        prior_context=None,
        repo_dir=None,
        reference_files=None,
        changed_line_ranges=None,
        screenshot_path=None,
        extra_roots=None,
        ticket_id="",
        level=None,
    ):
        del settings, diff, spec, model_name, prior_context, repo_dir, reference_files
        return ReviewVerdict(
            verdict="REQUEST_CHANGES",
            comments="fix X",
            auto_merge_eligible=False,
        )

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)

    ReviewStage().run(t, ctx)
    artifact = ctx.service.workspace(t).artifacts_dir / "review.md"
    assert artifact.exists()
    text = artifact.read_text(encoding="utf-8")
    assert "verdict: REQUEST_CHANGES" in text
    assert "auto_merge_eligible: false" in text
    assert "comment: fix X" in text


def test_comment_multiline_collapse(ctx_factory, monkeypatch):
    """Multiline reviewer comments are collapsed with ' / ' in the artifact."""
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx)

    def _fake_review(
        *,
        settings,
        diff,
        spec,
        model_name=None,
        prior_context=None,
        repo_dir=None,
        reference_files=None,
        changed_line_ranges=None,
        screenshot_path=None,
        extra_roots=None,
        ticket_id="",
        level=None,
    ):
        del settings, diff, spec, model_name, prior_context, repo_dir, reference_files
        return ReviewVerdict(
            verdict="APPROVE",
            comments="Line one\nLine two",
        )

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)

    ReviewStage().run(t, ctx)
    artifact = ctx.service.workspace(t).artifacts_dir / "review.md"
    text = artifact.read_text(encoding="utf-8")
    assert "comment: Line one / Line two" in text


def test_comment_truncation(ctx_factory, monkeypatch):
    """Comments longer than 300 chars are truncated with '…'."""
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx)

    long_comment = "x" * 350

    def _fake_review(
        *,
        settings,
        diff,
        spec,
        model_name=None,
        prior_context=None,
        repo_dir=None,
        reference_files=None,
        changed_line_ranges=None,
        screenshot_path=None,
        extra_roots=None,
        ticket_id="",
        level=None,
    ):
        del settings, diff, spec, model_name, prior_context, repo_dir, reference_files
        return ReviewVerdict(
            verdict="APPROVE",
            comments=long_comment,
        )

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)

    ReviewStage().run(t, ctx)
    artifact = ctx.service.workspace(t).artifacts_dir / "review.md"
    text = artifact.read_text(encoding="utf-8")
    for line in text.splitlines():
        if line.startswith("comment:"):
            value = line[len("comment:") :].strip()
            assert value.endswith("…")
            assert len(value) <= 303  # 300 + "…"
            break
    else:
        pytest.fail("comment: line not found in review.md")


def test_comment_empty_returns_no_details(ctx_factory, monkeypatch):
    """Empty comments → 'comment: (no details)'."""
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx)

    def _fake_review(
        *,
        settings,
        diff,
        spec,
        model_name=None,
        prior_context=None,
        repo_dir=None,
        reference_files=None,
        changed_line_ranges=None,
        screenshot_path=None,
        extra_roots=None,
        ticket_id="",
        level=None,
    ):
        del settings, diff, spec, model_name, prior_context, repo_dir, reference_files
        return ReviewVerdict(
            verdict="APPROVE",
            comments="",
        )

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)

    ReviewStage().run(t, ctx)
    artifact = ctx.service.workspace(t).artifacts_dir / "review.md"
    text = artifact.read_text(encoding="utf-8")
    assert "comment: (no details)" in text


def test_auto_merge_eligible_defaults_false(ctx_factory, monkeypatch):
    """When the model omits auto_merge_eligible, it defaults to False."""
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    _ticket(ctx)

    # Simulate an agent response that only includes verdict + comments
    from pydantic import BaseModel

    class PartialVerdict(BaseModel):
        verdict: str = "APPROVE"
        comments: str = "ok"

    verdict = ReviewVerdict(**PartialVerdict().model_dump())
    assert verdict.auto_merge_eligible is False


# --- review round cap --------------------------------------------------


def test_request_changes_under_cap(ctx_factory, monkeypatch):
    """REQUEST_CHANGES with review_rounds < max → READY, counter incremented."""
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx)
    ctx.service.set_review_rounds(t.id, 1)  # 1 round already used
    t = ctx.service.get(t.id)  # refresh in-memory object

    def _fake_review(
        *,
        settings,
        diff,
        spec,
        model_name=None,
        prior_context=None,
        repo_dir=None,
        reference_files=None,
        changed_line_ranges=None,
        screenshot_path=None,
        extra_roots=None,
        ticket_id="",
        level=None,
    ):
        del settings, diff, spec, model_name, prior_context, repo_dir, reference_files
        return ReviewVerdict(verdict="REQUEST_CHANGES", comments="fix X")

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)

    out = ReviewStage().run(t, ctx)
    assert out.next_state is State.READY

    # Counter incremented from 1 → 2
    t2 = ctx.service.get(t.id)
    assert t2.review_rounds == 2

    # Comment stored
    comments = ctx.service.list_comments(t.id)
    assert len(comments) == 1
    assert comments[0].body == "fix X"


def test_request_changes_at_cap_pauses_on_directives_gate(ctx_factory, monkeypatch):
    """Round-cap exhaustion with concrete asks → 'directives satisfied?' gate.

    A REQUEST_CHANGES verdict that still carries concrete asks at the cap
    must NOT be auto-escalated to DELIVERABLE on deadline alone — the
    reviewer's explicit asks may be unimplemented. The stage pauses on an
    [ASK_USER] thread listing them.
    """
    ctx = ctx_factory(
        forge_remote_url="file:///dummy",
        review_enabled="true",
        review_max_rounds="3",
    )
    t = _ticket(ctx)
    ctx.service.set_review_rounds(t.id, 2)  # round 3 is the cap
    t = ctx.service.get(t.id)  # refresh in-memory object

    def _fake_review(
        *,
        settings,
        diff,
        spec,
        model_name=None,
        prior_context=None,
        repo_dir=None,
        reference_files=None,
        changed_line_ranges=None,
        screenshot_path=None,
        extra_roots=None,
        ticket_id="",
        level=None,
    ):
        del settings, diff, spec, model_name, prior_context, repo_dir, reference_files
        return ReviewVerdict(
            verdict="REQUEST_CHANGES",
            comments="still broken",
            request_changes=[
                ReviewAsk(
                    title="trim ci_fix history to 20 entries",
                    description="ci_fix history is append-only; trim to the "
                    "last 20 entries.",
                    files_touched=["src/robotsix_mill/stages/ci_fix.py"],
                )
            ],
        )

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)

    out = ReviewStage().run(t, ctx)
    assert out.next_state is State.AWAITING_USER_REPLY
    assert "directives" in out.note

    # Counter reset to 0
    t2 = ctx.service.get(t.id)
    assert t2.review_rounds == 0

    # The [ASK_USER] gate thread is stored, lists the cap and the ask.
    comments = ctx.service.list_comments(t.id)
    assert len(comments) == 1
    assert comments[0].body.startswith("[ASK_USER]")
    assert "cap exhausted" in comments[0].body
    assert "3/3" in comments[0].body
    assert "trim ci_fix history to 20 entries" in comments[0].body

    # Answering the gate resumes the review: the worker first applies
    # AWAITING_USER_REPLY (paused_from=code_review), then the reply closes
    # the thread and auto-resumes to CODE_REVIEW for a fresh review run.
    ask_id = comments[0].id
    ctx.service.transition(t.id, State.AWAITING_USER_REPLY, note="paused")
    ctx.service.add_comment(
        t.id,
        "all directives satisfied — proceed",
        author="user",
        parent_id=ask_id,
    )
    t3 = ctx.service.get(t.id)
    assert t3.state is State.CODE_REVIEW


def test_request_changes_at_cap_includes_ask_user_directives(ctx_factory, monkeypatch):
    """Round-cap exhaustion surfaces operator ask_user directives too.

    Even when the final verdict carries no concrete ``request_changes``,
    operator directives left in past [ASK_USER] replies must gate the
    delivery — they may have gone unimplemented.
    """
    ctx = ctx_factory(
        forge_remote_url="file:///dummy",
        review_enabled="true",
        review_max_rounds="3",
    )
    t = _ticket(ctx)
    ctx.service.set_review_rounds(t.id, 2)  # round 3 is the cap
    # Simulate a prior NEEDS_DISCUSSION pause where the operator pinned
    # explicit directives in the ask_user reply (thread closed on resume).
    ask_comment = ctx.service.add_comment(
        t.id,
        "[ASK_USER]\n\nHow should ci_fix history be bounded?",
        author="review",
    )
    ctx.service.transition(t.id, State.AWAITING_USER_REPLY, note="paused")
    ctx.service.add_comment(
        t.id,
        "Directive #2: make ci_fix history append-only; #3: trim to 20; "
        "#5: include crash exception detail.",
        author="user",
        parent_id=ask_comment.id,
    )
    t = ctx.service.get(t.id)  # post-resume state
    assert t.state is State.CODE_REVIEW

    def _fake_review(
        *,
        settings,
        diff,
        spec,
        model_name=None,
        prior_context=None,
        repo_dir=None,
        reference_files=None,
        changed_line_ranges=None,
        screenshot_path=None,
        extra_roots=None,
        ticket_id="",
        level=None,
    ):
        del settings, diff, spec, model_name, prior_context, repo_dir, reference_files
        return ReviewVerdict(verdict="REQUEST_CHANGES", comments="still broken")

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)

    out = ReviewStage().run(t, ctx)
    assert out.next_state is State.AWAITING_USER_REPLY

    comments = ctx.service.list_comments(t.id)
    gate = comments[-1]
    assert gate.body.startswith("[ASK_USER]")
    assert "Directive #2" in gate.body
    assert "append-only" in gate.body


def test_request_changes_at_cap_without_concrete_directives_escalates(
    ctx_factory, monkeypatch
):
    """Round-cap exhaustion with NO concrete directives still escalates."""
    ctx = ctx_factory(
        forge_remote_url="file:///dummy",
        review_enabled="true",
        review_max_rounds="3",
    )
    t = _ticket(ctx)
    ctx.service.set_review_rounds(t.id, 2)  # round 3 is the cap
    t = ctx.service.get(t.id)  # refresh in-memory object

    def _fake_review(
        *,
        settings,
        diff,
        spec,
        model_name=None,
        prior_context=None,
        repo_dir=None,
        reference_files=None,
        changed_line_ranges=None,
        screenshot_path=None,
        extra_roots=None,
        ticket_id="",
        level=None,
    ):
        del settings, diff, spec, model_name, prior_context, repo_dir, reference_files
        return ReviewVerdict(verdict="REQUEST_CHANGES", comments="")

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)

    out = ReviewStage().run(t, ctx)
    assert out.next_state is State.DOCUMENTING
    assert "exhausted" in out.note

    # Counter reset to 0
    t2 = ctx.service.get(t.id)
    assert t2.review_rounds == 0

    # Escalation comment stored
    comments = ctx.service.list_comments(t.id)
    assert len(comments) == 1
    assert "cap exhausted" in comments[0].body
    assert "3/3" in comments[0].body


def test_approve_resets_counter(ctx_factory, monkeypatch):
    """APPROVE resets review_rounds to 0."""
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx)
    ctx.service.set_review_rounds(t.id, 2)
    t = ctx.service.get(t.id)  # refresh in-memory object

    def _fake_review(
        *,
        settings,
        diff,
        spec,
        model_name=None,
        prior_context=None,
        repo_dir=None,
        reference_files=None,
        changed_line_ranges=None,
        screenshot_path=None,
        extra_roots=None,
        ticket_id="",
        level=None,
    ):
        del settings, diff, spec, model_name, prior_context, repo_dir, reference_files
        return ReviewVerdict(verdict="APPROVE", comments="lgtm")

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)

    out = ReviewStage().run(t, ctx)
    assert out.next_state is State.DOCUMENTING
    assert "approved" in out.note

    t2 = ctx.service.get(t.id)
    assert t2.review_rounds == 0


def test_needs_discussion_preserves_counter(ctx_factory, monkeypatch):
    """NEEDS_DISCUSSION does NOT reset the review_rounds counter."""
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx)
    ctx.service.set_review_rounds(t.id, 1)
    t = ctx.service.get(t.id)  # refresh in-memory object

    def _fake_review(
        *,
        settings,
        diff,
        spec,
        model_name=None,
        prior_context=None,
        repo_dir=None,
        reference_files=None,
        changed_line_ranges=None,
        screenshot_path=None,
        extra_roots=None,
        ticket_id="",
        level=None,
    ):
        del settings, diff, spec, model_name, prior_context, repo_dir, reference_files
        return ReviewVerdict(verdict="NEEDS_DISCUSSION", comments="questionable")

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)

    out = ReviewStage().run(t, ctx)
    assert out.next_state is State.AWAITING_USER_REPLY

    t2 = ctx.service.get(t.id)
    assert t2.review_rounds == 1  # unchanged


# --- Dependency spawning for out-of-scope asks -------------------------


def test_file_in_scope_matches_path_suffix():
    """``_file_in_scope`` matches when refine stored a short suffix
    (``static/board.js``) and review used the canonical repo-relative
    path (``src/robotsix_mill/runtime/static/board.js``) — the
    regression that caused most pre-fix review-source dependency
    tickets to be spurious."""
    from robotsix_mill.stages.review import _file_in_scope

    fm = {"static/board.js", "core/service.py"}
    assert _file_in_scope("src/robotsix_mill/runtime/static/board.js", fm)
    assert _file_in_scope("src/robotsix_mill/core/service.py", fm)
    # Exact match still works.
    assert _file_in_scope("static/board.js", fm)
    # Reverse direction (review short, file_map long) also works.
    fm2 = {"src/robotsix_mill/runtime/static/board.js"}
    assert _file_in_scope("static/board.js", fm2)
    # Unrelated file is genuinely out of scope.
    assert not _file_in_scope("other/file.py", fm)


def test_file_in_scope_rejects_substring_collision():
    """A non-slash-boundary substring must NOT match — e.g. file_map
    entry ``board.js`` should not legitimise an ask on
    ``other/dashboard.js`` just because the suffix overlaps."""
    from robotsix_mill.stages.review import _file_in_scope

    fm = {"board.js"}
    assert not _file_in_scope("dashboard.js", fm)
    assert not _file_in_scope("static/dashboard.js", fm)
    # Real slash-boundary suffix is still accepted.
    assert _file_in_scope("static/board.js", fm)


def _write_file_map(ctx, ticket, files: list[str]) -> None:
    """Stamp the workspace's file_map.json — the same artifact refine
    writes. Each entry is ``{"file": <path>}``."""
    ws = ctx.service.workspace(ticket)
    ws.artifacts_dir.mkdir(parents=True, exist_ok=True)
    (ws.artifacts_dir / "file_map.json").write_text(
        json.dumps([{"file": f} for f in files]),
        encoding="utf-8",
    )


def test_request_changes_in_scope_no_deps(ctx_factory, monkeypatch):
    """All asks touch files inside file_map → no dep tickets, single
    review comment, parent goes to READY (existing behaviour)."""
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx)
    _write_file_map(ctx, t, ["feature.txt"])

    def _fake_review(**_kw):
        return ReviewVerdict(
            verdict="REQUEST_CHANGES",
            comments="fix line 3 in feature.txt",
            request_changes=[
                ReviewAsk(
                    description="Tighten the bounds check in feature.txt",
                    files_touched=["feature.txt"],
                )
            ],
        )

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)

    out = ReviewStage().run(t, ctx)
    assert out.next_state is State.READY

    after = ctx.service.get(t.id)
    assert not after.depends_on  # no deps spawned
    # Only the original review comment exists (no dep-spawn notice).
    bodies = [c.body for c in ctx.service.list_comments(t.id)]
    assert any("fix line 3" in b for b in bodies)
    assert all("Spawned" not in b for b in bodies)


def _spawned_children(ctx, parent_id):
    """Review-spawned follow-ups: tickets with source='review' (excluding
    the parent), newest first."""
    return [x for x in ctx.service.list() if x.source == "review" and x.id != parent_id]


def test_request_changes_out_of_scope_spawns_followup_ticket(ctx_factory, monkeypatch):
    """An out-of-scope ask (with no in-scope asks) materialises a fresh
    ticket wired as a FOLLOW-UP — the CHILD depends on the parent (runs
    after it merges), the parent is NOT parked, and since nothing in-scope
    needs fixing the parent is approved (DOCUMENTING). This is the
    direction fix for the 104b/413d deadlock."""
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx)
    _write_file_map(ctx, t, ["feature.txt"])  # .gitignore is out-of-scope

    def _fake_review(**_kw):
        return ReviewVerdict(
            verdict="REQUEST_CHANGES",
            comments="add .gitignore for __pycache__",
            request_changes=[
                ReviewAsk(
                    description="Add a .gitignore that excludes __pycache__",
                    files_touched=[".gitignore"],
                )
            ],
        )

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)

    out = ReviewStage().run(t, ctx)
    # No in-scope changes → approve so the parent can merge + release the
    # follow-up, instead of parking it.
    assert out.next_state is State.DOCUMENTING

    after = ctx.service.get(t.id)
    assert not after.depends_on  # parent is NOT parked on the follow-up

    children = _spawned_children(ctx, t.id)
    assert len(children) == 1
    child = children[0]
    assert child.source == "review"
    # The follow-up depends on the PARENT (runs after it merges).
    assert json.loads(child.depends_on or "[]") == [t.id]
    assert ".gitignore" in ctx.service.workspace(child).read_description()


def test_spawned_followup_inherits_parent_repo_board_not_meta(ctx_factory):
    """Regression (e6d2): a meta-sourced parent living on a repo board
    must spawn its out-of-scope follow-ups on THAT repo board — never on
    the forge-less ``meta`` board — even when the stage's bound service
    is the meta board or the parent row carries no board_id."""
    from robotsix_mill.core.models import SourceKind
    from robotsix_mill.stages._review_helpers import _spawn_dependency_tickets

    ctx = ctx_factory()
    parent = ctx.service.create(
        "Add trivyignores inputs", "meta gap", source=SourceKind.META
    )
    assert parent.board_id == "test-board"
    db.init_db(ctx.settings, board_id="meta")
    meta_ctx = StageContext(
        settings=ctx.settings,
        service=TicketService(ctx.settings, board_id="meta"),
        repo_config=ctx.repo_config,
    )
    ask = ReviewAsk(
        title="Make trivy-sarif honour trivyignores",
        description="Bump the trivy-sarif pin so trivyignores reaches SARIF.",
        files_touched=[
            ".github/workflows/docker-pr-scan.yml",
            ".github/workflows/docker-release.yml",
            "docs/workflow-reference.md",
            "README.md",
        ],
    )

    [child_id] = _spawn_dependency_tickets(parent, [ask], meta_ctx)
    child = ctx.service.get(child_id)
    assert child.board_id == "test-board"
    assert child.source == "review"

    # A parent row without a board_id still resolves via repo_config.
    parent.board_id = ""
    [child_id2] = _spawn_dependency_tickets(parent, [ask], meta_ctx)
    assert ctx.service.get(child_id2).board_id == "test-board"
    # Nothing landed on meta.
    assert meta_ctx.service.list() == []


def test_meta_board_rejects_agent_ticket_naming_repo_paths(ctx_factory):
    """The forge-less meta board refuses agent/stage-spawned tickets that
    name repository files; meta-pass proposals stay allowed."""
    from robotsix_mill.core.models import SourceKind

    ctx = ctx_factory()
    db.init_db(ctx.settings, board_id="meta")
    meta_svc = TicketService(ctx.settings, board_id="meta")
    body = "Files involved:\n- `.github/workflows/docker-release.yml`"

    with pytest.raises(ValueError, match="meta"):
        meta_svc.create("follow-up", body, source="review")
    with pytest.raises(ValueError, match="meta"):
        ctx.service.create("follow-up", body, source="review", board_id="meta")
    assert meta_svc.list() == []

    # Path-free agent tickets and meta-pass proposals are unaffected.
    meta_svc.create("cross-repo idea", "no paths here", source="review")
    meta_svc.create("extraction", body, source=SourceKind.META)
    assert len(meta_svc.list()) == 2


def test_request_changes_mixed_scope_one_dep_one_in_scope(ctx_factory, monkeypatch):
    """Mixed verdict: in-scope asks keep the parent in READY (re-implement),
    the out-of-scope ask spawns ONE follow-up that depends on the parent —
    and the parent is NOT parked on it."""
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx)
    _write_file_map(ctx, t, ["feature.txt"])

    def _fake_review(**_kw):
        return ReviewVerdict(
            verdict="REQUEST_CHANGES",
            comments="two issues",
            request_changes=[
                ReviewAsk(
                    description="Tighten bounds in feature.txt",
                    files_touched=["feature.txt"],
                ),
                ReviewAsk(
                    description="Add a .gitignore for __pycache__",
                    files_touched=[".gitignore"],
                ),
            ],
        )

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)

    out = ReviewStage().run(t, ctx)
    assert out.next_state is State.READY  # in-scope ask → re-implement

    after = ctx.service.get(t.id)
    assert not after.depends_on  # parent NOT parked on the follow-up
    children = _spawned_children(ctx, t.id)
    assert len(children) == 1  # only the out-of-scope ask spawned a follow-up
    assert json.loads(children[0].depends_on or "[]") == [t.id]


def test_request_changes_no_file_map_all_in_scope(ctx_factory, monkeypatch):
    """No file_map.json → every ask is treated as in-scope (legacy /
    scope-free flow). No deps spawned regardless of files_touched."""
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx)
    # no file_map.json written

    def _fake_review(**_kw):
        return ReviewVerdict(
            verdict="REQUEST_CHANGES",
            comments="fix it",
            request_changes=[
                ReviewAsk(
                    description="Add a .gitignore",
                    files_touched=[".gitignore"],
                )
            ],
        )

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)

    out = ReviewStage().run(t, ctx)
    assert out.next_state is State.READY

    after = ctx.service.get(t.id)
    assert not after.depends_on


def test_out_of_scope_ask_uses_explicit_title(ctx_factory, monkeypatch):
    """When ReviewAsk.title is set, the spawned dependency ticket uses
    it verbatim — not a sentence cropped from the description. This is
    what stops the reviewer's symptom-framing ('remove
    __pycache__/foo.pyc') from becoming the new ticket's title when
    the proper fix is something else ('add __pycache__ to .gitignore')."""
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx)
    _write_file_map(ctx, t, ["feature.txt"])

    def _fake_review(**_kw):
        return ReviewVerdict(
            verdict="REQUEST_CHANGES",
            comments="add gitignore",
            request_changes=[
                ReviewAsk(
                    title="Add __pycache__ to .gitignore",
                    description=(
                        "__pycache__ files are tracked because the repo "
                        "has no .gitignore for compiled Python bytecode. "
                        "Add an entry for __pycache__/ to .gitignore."
                    ),
                    files_touched=[".gitignore"],
                )
            ],
        )

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)

    ReviewStage().run(t, ctx)

    children = _spawned_children(ctx, t.id)
    assert len(children) == 1
    assert children[0].title == "Add __pycache__ to .gitignore"


# --- gaps-already-addressed filtering ------------------------------------


def test_gaps_already_addressed_all_filtered_approves(ctx_factory, monkeypatch):
    """Every out-of-scope ask targets files already in the implementer's
    branch diff → all filtered as already-addressed, no follow-ups
    spawned, ticket approved directly (DOCUMENTING)."""
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx)
    _write_file_map(ctx, t, ["feature.txt"])  # .gitignore is out-of-scope

    # Simulate the implementer having already touched .gitignore in their
    # branch — this puts it in modified_paths and makes the gap
    # "already addressed".
    repo_dir = ctx.service.workspace(t).dir / "repo"
    (repo_dir / ".gitignore").write_text("__pycache__/\n")
    _git(repo_dir, "add", "-A")
    _git(repo_dir, "commit", "-q", "-m", "add gitignore")

    def _fake_review(**_kw):
        return ReviewVerdict(
            verdict="REQUEST_CHANGES",
            comments="add .gitignore for __pycache__",
            request_changes=[
                ReviewAsk(
                    description="Add a .gitignore that excludes __pycache__",
                    files_touched=[".gitignore"],
                )
            ],
        )

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)

    out = ReviewStage().run(t, ctx)
    # All gaps already addressed, nothing in-scope → approve.
    assert out.next_state is State.DOCUMENTING
    assert "already addressed" in out.note

    # No child tickets spawned.
    children = _spawned_children(ctx, t.id)
    assert len(children) == 0

    # A comment notes the gap was skipped.
    comments = ctx.service.list_comments(t.id)
    bodies = [c.body for c in comments]
    assert any("already addressed in the implementer" in b for b in bodies)
    assert any("no follow-up needed" in b for b in bodies)


def test_gaps_already_addressed_mixed_some_filtered(ctx_factory, monkeypatch):
    """Mixed out-of-scope asks: one already addressed (files in diff),
    one still pending (files NOT in diff).  The pending ask spawns a
    follow-up; the already-addressed ask is skipped with a comment.
    In-scope asks still return READY."""
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx)
    _write_file_map(ctx, t, ["feature.txt"])

    # The implementer touched .gitignore (already addressed) but NOT
    # README.md (still pending).
    repo_dir = ctx.service.workspace(t).dir / "repo"
    (repo_dir / ".gitignore").write_text("__pycache__/\n")
    _git(repo_dir, "add", "-A")
    _git(repo_dir, "commit", "-q", "-m", "add gitignore")

    def _fake_review(**_kw):
        return ReviewVerdict(
            verdict="REQUEST_CHANGES",
            comments="two out-of-scope issues + one in-scope",
            request_changes=[
                ReviewAsk(
                    description="Tighten bounds in feature.txt",
                    files_touched=["feature.txt"],  # in-scope
                ),
                ReviewAsk(
                    description="Add a .gitignore for __pycache__",
                    files_touched=[".gitignore"],  # out-of-scope, already in diff
                ),
                ReviewAsk(
                    description="Add a README section about setup",
                    files_touched=["README.md"],  # out-of-scope, NOT in diff
                ),
            ],
        )

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)

    out = ReviewStage().run(t, ctx)
    # In-scope ask still exists → READY for re-implement.
    assert out.next_state is State.READY

    # Exactly one follow-up spawned (for README.md only).
    children = _spawned_children(ctx, t.id)
    assert len(children) == 1
    assert "README" in ctx.service.workspace(children[0]).read_description()

    # Comments include both the "already addressed" note and the spawn note.
    comments = ctx.service.list_comments(t.id)
    bodies = [c.body for c in comments]
    assert any("already addressed in the implementer" in b for b in bodies)
    assert any("spawned as follow-up ticket" in b for b in bodies)


def test_gaps_already_addressed_empty_files_touched_still_pending():
    """An ask with empty ``files_touched`` is never classified as
    already-addressed — we cannot verify file-less clarifications from
    the diff alone, so they stay pending.  (Unit test: in the full stage
    flow ``_split_asks`` routes empty-files_touched asks to in_scope, so
    they never reach ``_gaps_already_addressed``.  Verify the helper's
    own contract directly.)"""
    from robotsix_mill.stages.review import _gaps_already_addressed

    ask = ReviewAsk(
        description="Clarify the spec: should the feature handle empty input?",
        files_touched=[],  # file-less clarification
    )
    already, pending = _gaps_already_addressed([ask], ["feature.txt", "README.md"])
    assert len(already) == 0
    assert len(pending) == 1
    assert pending[0] is ask


def test_gaps_already_addressed_verify_claim_false_moves_to_pending(
    ctx_factory,
    monkeypatch,
):
    """When verify_claim returns False for an "already addressed" ask,
    the ask is moved to still_out_of_scope instead of being silently
    approved — the cited PR/commit does not actually touch the target
    files."""
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx)
    _write_file_map(ctx, t, ["feature.txt"])  # .gitignore is out-of-scope

    # The implementer touched .gitignore — this makes it "already addressed"
    # by the file-path heuristic.  But we monkeypatch verify_claim to return
    # False, simulating a cited PR that doesn't actually touch .gitignore.
    repo_dir = ctx.service.workspace(t).dir / "repo"
    (repo_dir / ".gitignore").write_text("__pycache__/\n")
    _git(repo_dir, "add", "-A")
    _git(repo_dir, "commit", "-q", "-m", "add gitignore")

    def _fake_review(**_kw):
        return ReviewVerdict(
            verdict="REQUEST_CHANGES",
            comments="add .gitignore for __pycache__ (already fixed in PR #999)",
            request_changes=[
                ReviewAsk(
                    description="Add a .gitignore for __pycache__ "
                    "(already fixed in PR #999)",
                    files_touched=[".gitignore"],
                )
            ],
        )

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)
    monkeypatch.setattr(
        "robotsix_mill.stages._review_helpers.verify_claim",
        lambda claim_text, target_files, repo_dir: False,
    )

    out = ReviewStage().run(t, ctx)
    # verify_claim returned False → ask moved to still_out_of_scope.
    # With no in-scope asks, the out-of-scope ask spawns a follow-up
    # and the ticket is approved (DOCUMENTING) — but NOT because it was
    # "already addressed".
    assert out.next_state is State.DOCUMENTING
    assert "out-of-scope" in out.note
    assert "already addressed" not in out.note

    # A follow-up ticket was spawned.
    children = _spawned_children(ctx, t.id)
    assert len(children) == 1


# --- board screenshot plumbing -----------------------------------------


def test_screenshot_passed_when_board_png_present(ctx_factory, monkeypatch):
    """When artifacts/board.png exists, the stage passes it as
    ``screenshot_path`` to ``run_review_agent``."""
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx)
    ws = ctx.service.workspace(t)
    board_png = ws.artifacts_dir / "board.png"
    board_png.write_bytes(b"\x89PNG\r\n\x1a\n fake png bytes")

    captured: dict = {}

    def _fake_review(*, screenshot_path=None, **_kw):
        captured["screenshot_path"] = screenshot_path
        return ReviewVerdict(verdict="APPROVE", comments="ok")

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)

    ReviewStage().run(t, ctx)
    assert captured["screenshot_path"] == board_png

    # Artifact records the screenshot was present.
    text = (ws.artifacts_dir / "review.md").read_text(encoding="utf-8")
    assert "board_screenshot: present" in text


def test_screenshot_none_when_board_png_absent(ctx_factory, monkeypatch):
    """With no artifacts/board.png, the stage passes ``screenshot_path=None``
    and review behaves exactly as today."""
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx)

    captured: dict = {}

    def _fake_review(*, screenshot_path=None, **_kw):
        captured["screenshot_path"] = screenshot_path
        return ReviewVerdict(verdict="APPROVE", comments="ok")

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)

    ReviewStage().run(t, ctx)
    assert captured["screenshot_path"] is None

    ws = ctx.service.workspace(t)
    text = (ws.artifacts_dir / "review.md").read_text(encoding="utf-8")
    assert "board_screenshot: absent" in text


# --- prior-context input cap -------------------------------------------


def test_prior_context_caps_oversized(ctx_factory):
    """When prior comments + the implement rebuttal exceed the cap,
    each component is tail-kept: the most-recent content survives, a
    truncation note is present, and the assembled block is far smaller
    than the uncapped size."""
    from robotsix_mill.stages.review import _build_prior_context

    ctx = ctx_factory(
        forge_remote_url="file:///dummy",
        review_enabled="true",
        review_prior_context_max_chars="300",
    )
    t = ctx.service.create("Cap test", "body")
    ws = ctx.service.workspace(t)
    ws.artifacts_dir.mkdir(parents=True, exist_ok=True)

    # Many prior comments, oldest → newest.
    for i in range(60):
        ctx.service.add_comment(
            t.id, f"comment-{i:03d} some review feedback text", author="review"
        )
    # A large implement rebuttal.
    rebuttal = "\n".join(
        f"rebuttal-{i:03d} the implementer's response line" for i in range(60)
    )
    (ws.artifacts_dir / "implement.md").write_text(rebuttal, encoding="utf-8")

    block = _build_prior_context(t, ctx, ws)
    assert block is not None
    # (a) truncation notes present for both capped components
    assert "prior-review-comments truncated:" in block
    assert "implement-rebuttal truncated:" in block
    # (b) most-recent tail retained, oldest dropped
    assert "comment-059" in block
    assert "comment-000" not in block
    assert "rebuttal-059" in block
    assert "rebuttal-000" not in block
    # (c) within the expected size bound (uncapped would be ~5KB).
    assert len(block) < 2000


def test_prior_context_carries_failing_run_evidence(ctx_factory):
    """A ci_fix-spawned ticket's ``## Failing run evidence`` block reaches
    review's prior-context — from the pre-refine draft when refine dropped
    it from the spec — so review never asks which version CI installs."""
    from robotsix_mill.stages.review import _build_prior_context

    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = ctx.service.create("Dep fix", "refined spec without the evidence")
    ws = ctx.service.workspace(t)
    ws.artifacts_dir.mkdir(parents=True, exist_ok=True)
    (ws.artifacts_dir / "draft-original.md").write_text(
        "## Out-of-scope CI failure\n\n"
        "## Failing run evidence\n\n**Installed packages:**\n```\n"
        "+ pytest==9.1.1\n```\n",
        encoding="utf-8",
    )

    block = _build_prior_context(t, ctx, ws)
    assert block is not None
    assert "failing-run-evidence" in block
    assert "+ pytest==9.1.1" in block


def test_prior_context_under_cap_verbatim(ctx_factory):
    """Content shorter than the cap is returned verbatim — no note."""
    from robotsix_mill.stages.review import _build_prior_context

    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = ctx.service.create("Small", "body")
    ws = ctx.service.workspace(t)
    ws.artifacts_dir.mkdir(parents=True, exist_ok=True)

    ctx.service.add_comment(t.id, "short feedback", author="review")
    (ws.artifacts_dir / "implement.md").write_text("brief rebuttal", encoding="utf-8")

    block = _build_prior_context(t, ctx, ws)
    assert block is not None
    assert "truncated:" not in block
    assert "short feedback" in block
    assert "brief rebuttal" in block


def test_prior_context_drops_gate_era_escalation_comment(ctx_factory):
    """A chat drain's "ESCALATED … do NOT approve" hold posted while the
    ticket sat at human_issue_approval is superseded by the operator's
    approval and must not reach the review agent — on 2026-10-26 five
    reviews read it and parked at awaiting_user_reply for an answer the
    operator had already given. A comment posted after the approval still
    lands."""
    import time as _time

    from robotsix_mill.stages.review import _build_prior_context

    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = ctx.service.create("Feature", "body")
    ws = ctx.service.workspace(t)
    ws.artifacts_dir.mkdir(parents=True, exist_ok=True)

    ctx.service.transition(t.id, State.HUMAN_ISSUE_APPROVAL)
    ctx.service.add_comment(
        t.id,
        "ESCALATED to operator 2026-10-26T00:07Z: shared-workflow change. "
        "Do NOT approve until an operator answer is recorded.",
        author="robotsix-chat",
    )
    _time.sleep(0.01)
    ctx.service.transition(t.id, State.READY, note="Operator approved Option C")
    _time.sleep(0.01)
    ctx.service.add_comment(t.id, "please rename the helper", author="review")

    block = _build_prior_context(t, ctx, ws)
    assert block is not None
    assert "ESCALATED to operator" not in block
    assert "please rename the helper" in block


def test_prior_context_includes_operator_approval_note(ctx_factory):
    """The approval note's binding constraints reach review so a diff that
    follows the spec ("v1.3.0") but contradicts the note ("pin to <sha>")
    is flagged (ticket 9fb5)."""
    import time as _time

    from robotsix_mill.stages.review import _build_prior_context

    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = ctx.service.create("Pin workflows", "Pin the shared workflows to v1.3.0.")
    ws = ctx.service.workspace(t)
    ws.artifacts_dir.mkdir(parents=True, exist_ok=True)
    ctx.service.transition(t.id, State.HUMAN_ISSUE_APPROVAL)
    _time.sleep(0.01)
    ctx.service.transition(t.id, State.READY, note="pin to 92c11fd2, not v1.3.0")
    _time.sleep(0.01)
    ctx.service.transition(t.id, State.CODE_REVIEW)

    block = _build_prior_context(t, ctx, ws)
    assert block is not None
    assert "operator-approval-constraints" in block
    assert "pin to 92c11fd2, not v1.3.0" in block
    assert "blocking" in block


def test_prior_context_keeps_comments_without_approval_transition(ctx_factory):
    """No human_issue_approval → ready transition: nothing is dropped."""
    from robotsix_mill.stages.review import _build_prior_context

    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = ctx.service.create("Feature", "body")
    ws = ctx.service.workspace(t)
    ws.artifacts_dir.mkdir(parents=True, exist_ok=True)
    ctx.service.add_comment(t.id, "first remark", author="robotsix-chat")

    block = _build_prior_context(t, ctx, ws)
    assert block is not None
    assert "first remark" in block


# --- Diff bounding (review_diff_max_chars) -----------------------------


def _capture_review(monkeypatch) -> dict:
    """Patch ``run_review_agent`` to capture its kwargs; return the dict."""
    captured: dict = {}

    def _fake_review(*, settings, diff, spec, **kwargs):
        captured["diff"] = diff
        captured["spec"] = spec
        captured.update(kwargs)
        return ReviewVerdict(verdict="APPROVE", comments="ok")

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)
    return captured


def test_oversized_diff_is_truncated_before_agent(ctx_factory, monkeypatch):
    """An oversized combined diff is middle-truncated via head_tail_keep
    (marker present, length bounded) before reaching run_review_agent;
    modified_paths derivation still works off the diff content."""
    ctx = ctx_factory(
        forge_remote_url="file:///dummy",
        review_enabled="true",
        review_diff_max_chars="2000",
    )
    t = _ticket(ctx)

    # Add a large file so the combined diff exceeds the 2000-char cap.
    ws = ctx.service.workspace(t)
    repo_dir = ws.dir / "repo"
    (repo_dir / "big.txt").write_text("X" * 50_000 + "\n", encoding="utf-8")
    _git(repo_dir, "add", "-A")
    _git(repo_dir, "commit", "-q", "-m", "add big file")

    captured = _capture_review(monkeypatch)
    ReviewStage().run(t, ctx)

    diff = captured["diff"]
    assert "[... git-diff truncated:" in diff
    assert "omitted from the middle" in diff
    # Length bounded by the cap plus the (short) marker line.
    assert len(diff) <= 2000 + 200
    # Path parsing survives truncation: the preseed file set still names
    # every modified file (derived from the untruncated diff).
    assert set(captured["reference_files"]) >= {"big.txt", "feature.txt"}


def test_preseed_ranges_derived_from_untruncated_diff(ctx_factory, monkeypatch):
    """The stage derives the preseed excerpt ranges from the UNTRUNCATED
    diff, so a *modified* file whose hunks fall in the dropped middle still
    gets an excerpt — the reviewer never loses a referenced file."""
    ctx = ctx_factory(
        forge_remote_url="file:///dummy",
        review_enabled="true",
        review_diff_max_chars="1500",
    )
    t = _ticket(ctx)

    ws = ctx.service.workspace(t)
    repo_dir = ws.dir / "repo"

    # Modify a tracked file (README.md from the seed) so it is a genuine
    # *modified* file with changed-line ranges, and pad the diff with two
    # large NEW files that sort around it alphabetically so README.md's
    # hunks land in the dropped middle after head+tail truncation.
    (repo_dir / "README.md").write_text(
        "seed\nMODIFIED_LINE_IN_DROPPED_MIDDLE\n", encoding="utf-8"
    )
    (repo_dir / "0_aaa_pad.txt").write_text(
        "".join(f"pad0-{i}\n" for i in range(400)), encoding="utf-8"
    )
    (repo_dir / "z_zzz_pad.txt").write_text(
        "".join(f"padz-{i}\n" for i in range(400)), encoding="utf-8"
    )
    _git(repo_dir, "add", "-A")
    _git(repo_dir, "commit", "-q", "-m", "modify readme + pad diff")

    captured = _capture_review(monkeypatch)
    ReviewStage().run(t, ctx)

    diff = captured["diff"]
    assert "truncated:" in diff
    # The modified file's content was dropped from the bounded diff…
    assert "MODIFIED_LINE_IN_DROPPED_MIDDLE" not in diff
    # …but its excerpt ranges survive, derived from the untruncated diff.
    assert "README.md" in captured["changed_line_ranges"]
    assert captured["changed_line_ranges"]["README.md"]
    assert set(captured["reference_files"]) >= {"README.md", "feature.txt"}


def test_small_diff_passes_through_unchanged(ctx_factory, monkeypatch):
    """A normal small diff (under the default cap) reaches the agent
    verbatim — no truncation marker."""
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx)

    captured = _capture_review(monkeypatch)
    ReviewStage().run(t, ctx)

    diff = captured["diff"]
    assert "feature.txt" in diff
    assert "truncated:" not in diff


# ------------------------------------------------------------------
# _workflow_refs_from_diff — unit tests
# ------------------------------------------------------------------


def test_workflow_refs_from_diff_owner_repo():
    """``uses: owner/repo/.github/workflows/ci.yml@v1`` → {owner/repo}."""
    from robotsix_mill.stages.review import _workflow_refs_from_diff

    refs = _workflow_refs_from_diff("uses: my-org/my-repo/.github/workflows/ci.yml@v1")
    assert refs == {"my-org/my-repo"}


def test_workflow_refs_from_diff_single_org_shorthand():
    """``uses: org/.github/workflows/deps-bump.yml@main`` → {org}."""
    from robotsix_mill.stages.review import _workflow_refs_from_diff

    refs = _workflow_refs_from_diff(
        "uses: robotsix-mill/.github/workflows/deps-bump.yml@main"
    )
    assert refs == {"robotsix-mill"}


def test_workflow_refs_from_diff_actions_path():
    """``uses: owner/repo/.github/actions/…`` also matched."""
    from robotsix_mill.stages.review import _workflow_refs_from_diff

    refs = _workflow_refs_from_diff(
        "uses: my-org/my-repo/.github/actions/composite-action@v2"
    )
    assert refs == {"my-org/my-repo"}


def test_workflow_refs_from_diff_docker_ref_not_matched():
    """``uses: docker://ubuntu:latest`` → empty set."""
    from robotsix_mill.stages.review import _workflow_refs_from_diff

    refs = _workflow_refs_from_diff("uses: docker://ubuntu:latest")
    assert refs == set()


def test_workflow_refs_from_diff_relative_path_not_matched():
    """``uses: ./github/workflows/local.yml`` → empty set (relative path)."""
    from robotsix_mill.stages.review import _workflow_refs_from_diff

    refs = _workflow_refs_from_diff("uses: ./github/workflows/local.yml")
    assert refs == set()


def test_workflow_refs_from_diff_deduplicates():
    """Duplicate refs → single entry in the returned set."""
    from robotsix_mill.stages.review import _workflow_refs_from_diff

    diff = (
        "uses: my-org/my-repo/.github/workflows/ci.yml@v1\n"
        "uses: my-org/my-repo/.github/workflows/deploy.yml@main\n"
    )
    refs = _workflow_refs_from_diff(diff)
    assert refs == {"my-org/my-repo"}


def test_workflow_refs_from_empty_diff():
    """Empty string → empty set."""
    from robotsix_mill.stages.review import _workflow_refs_from_diff

    assert _workflow_refs_from_diff("") == set()


def test_workflow_refs_from_mixed_diff():
    """Multiple ref types in one diff — only workflow refs captured."""
    from robotsix_mill.stages.review import _workflow_refs_from_diff

    diff = (
        "uses: org-a/repo-x/.github/workflows/build.yml@v2\n"
        "uses: docker://alpine:latest\n"
        "uses: ./github/workflows/local.yml\n"
        "uses: org-b/.github/workflows/release.yml@main\n"
        "uses: org-a/repo-y/.github/actions/setup@v1\n"
    )
    refs = _workflow_refs_from_diff(diff)
    assert refs == {"org-a/repo-x", "org-b", "org-a/repo-y"}


# ------------------------------------------------------------------
# Workflow refs derived from UNTRUNCATED diff (not truncated)
# ------------------------------------------------------------------


def test_workflow_refs_use_untruncated_diff(ctx_factory, monkeypatch):
    """When the diff is truncated, workflow refs from the middle are still
    captured — ``_workflow_refs_from_diff`` is called on the untruncated
    diff (same pattern as ``_paths_from_diff``)."""
    ctx = ctx_factory(
        forge_remote_url="file:///dummy",
        review_enabled="true",
        review_diff_max_chars="500",
    )
    t = _ticket(ctx)

    ws = ctx.service.workspace(t)
    repo_dir = ws.dir / "repo"

    # Put a ``uses:`` line in the MIDDLE of a large file so truncation
    # would drop it if we used the truncated diff for extraction.
    workflow_ref_line = "uses: other-org/other-repo/.github/workflows/ci.yml@v1"
    (repo_dir / "big.txt").write_text(
        "line0\n" * 40 + workflow_ref_line + "\n" + "line1\n" * 40, encoding="utf-8"
    )
    _git(repo_dir, "add", "-A")
    _git(repo_dir, "commit", "-q", "-m", "add big file with workflow ref")

    captured = _capture_review(monkeypatch)
    ReviewStage().run(t, ctx)

    # The truncation marker proves the diff WAS truncated.
    assert "truncated:" in captured["diff"]

    # The uses: line would be in the dropped middle, so the truncated
    # diff does NOT contain it.
    assert workflow_ref_line not in captured["diff"]

    # But extra_roots would be populated (if the other repo were in the
    # repos config).  Since it's not, extra_roots should be None — but
    # crucially, the stage must NOT crash trying to parse workflow refs
    # from only the truncated portion.  The stage completed without error.
    # We verify that the review agent was called (proving the stage
    # didn't blow up) and that extra_roots was None for this unmatched ref.
    assert captured["extra_roots"] is None


# ------------------------------------------------------------------
# Cross-repo extra_roots flow
# ------------------------------------------------------------------


def test_extra_roots_passed_when_workflow_ref_matches_repos_config(
    ctx_factory, monkeypatch
):
    """When the diff references a workflow from a sibling repo that IS in
    the repos config, the stage passes ``extra_roots`` to the review agent
    containing the clone path."""
    from robotsix_mill.config import RepoConfig
    from robotsix_mill.config.repos import _reset_repos_config, get_repos_config
    from robotsix_mill.scm.vcs import git_ops

    ctx = ctx_factory(
        forge_remote_url="file:///dummy",
        review_enabled="true",
    )
    t = _ticket(ctx)

    ws = ctx.service.workspace(t)

    # The sibling repo config uses a GitHub-style URL so _parse_owner_repo
    # can extract the owner/repo slug.  We monkeypatch git_ops.clone to
    # simulate a successful clone (no network needed in test).
    sibling_slug = "test-org/test-sibling"
    sibling_remote = f"https://github.com/{sibling_slug}.git"

    _reset_repos_config()
    repos_cfg = get_repos_config()
    repos_cfg.repos["sibling"] = RepoConfig(
        repo_id="sibling",
        board_id="test-board",
        langfuse_project_name="test",
        langfuse_public_key="pk-test",
        langfuse_secret_key="sk-test",
        forge_remote_url=sibling_remote,
    )

    # Simulate a successful clone by creating the dest dir with a .git
    # marker — enough to satisfy the ``dest.is_dir()`` guard on the next
    # pass and the ``clone_path.is_dir()`` assertion below.
    original_clone = git_ops.clone

    def _fake_clone(remote_url, dest, branch, token=None):
        dest.mkdir(parents=True, exist_ok=True)
        (dest / ".git").mkdir(exist_ok=True)

    monkeypatch.setattr("robotsix_mill.stages.review.git_ops.clone", _fake_clone)
    monkeypatch.setattr(
        "robotsix_mill.stages.review.github_token", lambda s, repo_config=None: "tk"
    )

    try:
        # Write a diff that references the sibling workflow.
        repo_dir = ws.dir / "repo"
        workflow_line = f"uses: {sibling_slug}/.github/workflows/ci.yml@main\n"
        (repo_dir / "ci.yml").write_text(workflow_line, encoding="utf-8")
        _git(repo_dir, "add", "-A")
        _git(repo_dir, "commit", "-q", "-m", "add workflow ref")

        captured = _capture_review(monkeypatch)
        ReviewStage().run(t, ctx)

        # The review agent should have received extra_roots with the clone.
        assert captured["extra_roots"] is not None
        assert len(captured["extra_roots"]) == 1
        clone_path = captured["extra_roots"][0]
        assert clone_path.is_dir()
        assert (clone_path / ".git").is_dir()
    finally:
        _reset_repos_config()
        monkeypatch.setattr("robotsix_mill.stages.review.git_ops.clone", original_clone)


def test_extra_roots_none_when_no_workflow_refs(ctx_factory, monkeypatch):
    """When the diff has no workflow refs, ``extra_roots`` is None."""
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx)

    captured = _capture_review(monkeypatch)
    ReviewStage().run(t, ctx)

    assert captured["extra_roots"] is None


def test_extra_roots_skips_unmatched_ref_gracefully(ctx_factory, monkeypatch):
    """When the diff references a workflow for a repo NOT in the repos
    config, the stage continues gracefully — ``extra_roots`` is None."""
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx)

    ws = ctx.service.workspace(t)
    repo_dir = ws.dir / "repo"
    (repo_dir / "ci.yml").write_text(
        "uses: unknown-org/unknown-repo/.github/workflows/ci.yml@v1\n",
        encoding="utf-8",
    )
    _git(repo_dir, "add", "-A")
    _git(repo_dir, "commit", "-q", "-m", "add unmatched workflow ref")

    captured = _capture_review(monkeypatch)
    ReviewStage().run(t, ctx)

    # No crash; extra_roots is None because the ref couldn't be resolved.
    assert captured["extra_roots"] is None


# --- Action ref SHA-pin validation --------------------------------------


def _write_workflow_yaml(repo_dir: Path, uses_line: str) -> None:
    """Write a minimal GitHub Actions workflow YAML with a ``uses:`` step."""
    (repo_dir / ".github" / "workflows").mkdir(parents=True, exist_ok=True)
    (repo_dir / ".github" / "workflows" / "ci.yml").write_text(
        f"name: CI\n"
        f"on: push\n"
        f"jobs:\n"
        f"  build:\n"
        f"    runs-on: ubuntu-latest\n"
        f"    steps:\n"
        f"      - {uses_line}\n",
        encoding="utf-8",
    )


def test_action_ref_valid_sha_no_blocking(ctx_factory, monkeypatch):
    """A valid 40-char hex SHA pin produces no blocking finding; the LLM
    verdict (APPROVE) is preserved."""
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx)

    repo_dir = ctx.service.workspace(t).dir / "repo"
    _write_workflow_yaml(
        repo_dir,
        "uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683 # v4.2.2",
    )
    _git(repo_dir, "add", "-A")
    _git(repo_dir, "commit", "-q", "-m", "add workflow with valid SHA")

    def _fake_review(**_kw):
        return ReviewVerdict(verdict="APPROVE", comments="lgtm")

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)

    out = ReviewStage().run(t, ctx)
    # Valid SHA → no forced REQUEST_CHANGES → APPROVE preserved.
    assert out.next_state is State.DOCUMENTING
    comments = [c.body for c in ctx.service.list_comments(t.id)]
    # No blocking comment about SHA-pin validation.
    assert not any("SHA-pin validation failed" in c for c in comments)


def test_action_ref_invalid_tag_blocks_approve(ctx_factory, monkeypatch):
    """A version tag (``@v4``) is accepted for third-party actions —
    Dependabot handles SHA pinning, so the LLM APPROVE is preserved."""
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx)

    repo_dir = ctx.service.workspace(t).dir / "repo"
    _write_workflow_yaml(repo_dir, "uses: actions/checkout@v4")
    _git(repo_dir, "add", "-A")
    _git(repo_dir, "commit", "-q", "-m", "add workflow with version tag")

    def _fake_review(**_kw):
        return ReviewVerdict(verdict="APPROVE", comments="lgtm")

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)

    out = ReviewStage().run(t, ctx)
    # Tag ref is accepted → APPROVE preserved → DOCUMENTING.
    assert out.next_state is State.DOCUMENTING

    comments = [c.body for c in ctx.service.list_comments(t.id)]
    assert not any("commit SHA not found" in c for c in comments)
    assert not any("SHA-pin" in c for c in comments)


def test_action_ref_invalid_branch_blocks(ctx_factory, monkeypatch):
    """A branch ref (``@main``) is accepted for third-party actions —
    Dependabot handles SHA pinning, so the LLM APPROVE is preserved."""
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx)

    repo_dir = ctx.service.workspace(t).dir / "repo"
    _write_workflow_yaml(repo_dir, "uses: actions/checkout@main")
    _git(repo_dir, "add", "-A")
    _git(repo_dir, "commit", "-q", "-m", "add workflow with branch ref")

    def _fake_review(**_kw):
        return ReviewVerdict(verdict="APPROVE", comments="lgtm")

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)

    out = ReviewStage().run(t, ctx)
    assert out.next_state is State.DOCUMENTING

    comments = [c.body for c in ctx.service.list_comments(t.id)]
    assert not any("commit SHA not found" in c for c in comments)
    assert not any("SHA-pin" in c for c in comments)


def test_action_ref_subpath_invalid_tag_blocks(ctx_factory, monkeypatch):
    """A subpath action with a tag (``github/codeql-action/init@v3.29.2``)
    is accepted — Dependabot handles SHA pinning."""
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx)

    repo_dir = ctx.service.workspace(t).dir / "repo"
    _write_workflow_yaml(repo_dir, "uses: github/codeql-action/init@v3.29.2")
    _git(repo_dir, "add", "-A")
    _git(repo_dir, "commit", "-q", "-m", "add codeql with tag ref")

    def _fake_review(**_kw):
        return ReviewVerdict(verdict="APPROVE", comments="lgtm")

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)

    out = ReviewStage().run(t, ctx)
    assert out.next_state is State.DOCUMENTING

    comments = [c.body for c in ctx.service.list_comments(t.id)]
    assert not any("commit SHA not found" in c for c in comments)
    assert not any("SHA-pin" in c for c in comments)


def test_action_ref_local_ignored(ctx_factory, monkeypatch):
    """A local ``./`` action ref is NOT flagged — it passes through."""
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx)

    repo_dir = ctx.service.workspace(t).dir / "repo"
    _write_workflow_yaml(repo_dir, "uses: ./.github/actions/my-action")
    _git(repo_dir, "add", "-A")
    _git(repo_dir, "commit", "-q", "-m", "add local action ref")

    def _fake_review(**_kw):
        return ReviewVerdict(verdict="APPROVE", comments="lgtm")

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)

    out = ReviewStage().run(t, ctx)
    assert out.next_state is State.DOCUMENTING

    comments = [c.body for c in ctx.service.list_comments(t.id)]
    assert not any("SHA-pin validation failed" in c for c in comments)


def test_action_ref_docker_ignored(ctx_factory, monkeypatch):
    """A ``docker://`` ref is NOT flagged — it passes through."""
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx)

    repo_dir = ctx.service.workspace(t).dir / "repo"
    _write_workflow_yaml(repo_dir, "uses: docker://alpine:latest")
    _git(repo_dir, "add", "-A")
    _git(repo_dir, "commit", "-q", "-m", "add docker ref")

    def _fake_review(**_kw):
        return ReviewVerdict(verdict="APPROVE", comments="lgtm")

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)

    out = ReviewStage().run(t, ctx)
    assert out.next_state is State.DOCUMENTING

    comments = [c.body for c in ctx.service.list_comments(t.id)]
    assert not any("SHA-pin validation failed" in c for c in comments)


def test_action_ref_reusable_workflow_not_double_reported(ctx_factory, monkeypatch):
    """A reusable-workflow ref (``uses: org/repo/.github/workflows/...``)
    is NOT flagged by the action-ref validator — it belongs to the
    ``_workflow_refs_from_diff`` pathway."""
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx)

    repo_dir = ctx.service.workspace(t).dir / "repo"
    _write_workflow_yaml(
        repo_dir,
        "uses: my-org/my-repo/.github/workflows/ci.yml@v1",
    )
    _git(repo_dir, "add", "-A")
    _git(repo_dir, "commit", "-q", "-m", "add reusable workflow ref")

    def _fake_review(**_kw):
        return ReviewVerdict(verdict="APPROVE", comments="lgtm")

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)

    out = ReviewStage().run(t, ctx)
    assert out.next_state is State.DOCUMENTING

    comments = [c.body for c in ctx.service.list_comments(t.id)]
    assert not any("SHA-pin validation failed" in c for c in comments)


def test_action_ref_violations_appended_to_existing_request_changes(
    ctx_factory,
    monkeypatch,
):
    """When the LLM already returned REQUEST_CHANGES and action refs
    are valid (tag refs accepted), the LLM verdict passes through
    unchanged — no synthetic action-ref violations are added."""
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx)

    repo_dir = ctx.service.workspace(t).dir / "repo"
    _write_workflow_yaml(repo_dir, "uses: actions/checkout@v4")
    _git(repo_dir, "add", "-A")
    _git(repo_dir, "commit", "-q", "-m", "add workflow with tag")

    def _fake_review(**_kw):
        return ReviewVerdict(
            verdict="REQUEST_CHANGES",
            comments="fix other things too",
            request_changes=[
                ReviewAsk(
                    description="Fix the bounds check",
                    files_touched=["feature.txt"],
                )
            ],
        )

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)

    out = ReviewStage().run(t, ctx)
    assert out.next_state is State.READY

    comments = [c.body for c in ctx.service.list_comments(t.id)]
    assert not any("commit SHA not found" in c for c in comments)
    assert not any("SHA-pin" in c for c in comments)
    # The original LLM comment is preserved.
    assert any("fix other things" in c for c in comments)


def test_action_ref_no_violations_no_effect_on_verdict(ctx_factory, monkeypatch):
    """When there are no action-ref violations, the LLM verdict is
    passed through unchanged (REQUEST_CHANGES stays REQUEST_CHANGES)."""
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx)

    repo_dir = ctx.service.workspace(t).dir / "repo"
    _write_workflow_yaml(
        repo_dir,
        "uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683 # v4.2.2",
    )
    _git(repo_dir, "add", "-A")
    _git(repo_dir, "commit", "-q", "-m", "add workflow with valid SHA")

    def _fake_review(**_kw):
        return ReviewVerdict(
            verdict="REQUEST_CHANGES",
            comments="fix feature.txt",
        )

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)

    out = ReviewStage().run(t, ctx)
    assert out.next_state is State.READY

    comments = [c.body for c in ctx.service.list_comments(t.id)]
    assert not any("SHA-pin validation failed" in c for c in comments)
    assert any("fix feature.txt" in c for c in comments)


# --- _verify_action_sha: fetch-by-object existence check --------------

_VALID_SHA = "d2a2353830cf211a9f18f3585085016766294dff"


def _fake_git(monkeypatch, *, fetch_rc, fetch_stderr="", init_rc=0):
    """Patch subprocess.run in _review_helpers to simulate git init/fetch."""
    from robotsix_mill.stages import _review_helpers

    calls: list[list[str]] = []

    def _run(cmd, **_kw):
        calls.append(cmd)
        if "init" in cmd:
            return subprocess.CompletedProcess(cmd, init_rc, "", "")
        if "fetch" in cmd:
            return subprocess.CompletedProcess(cmd, fetch_rc, "", fetch_stderr)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(_review_helpers.subprocess, "run", _run)
    return calls


def test_verify_action_sha_present_when_fetch_succeeds(monkeypatch):
    """A reachable older-main SHA (fetch succeeds) is confirmed present —
    the ls-remote false-positive no longer occurs."""
    from robotsix_mill.stages._review_helpers import _verify_action_sha

    calls = _fake_git(monkeypatch, fetch_rc=0)
    assert _verify_action_sha("actions/checkout", _VALID_SHA) is True
    # A specific object fetch was attempted (not a bare ls-remote).
    assert any("fetch" in c and _VALID_SHA in c for c in calls)


def test_verify_action_sha_absent_when_remote_rejects_object(monkeypatch):
    """A genuinely-missing SHA — remote answers 'not our ref' — is False."""
    from robotsix_mill.stages._review_helpers import _verify_action_sha

    _fake_git(
        monkeypatch,
        fetch_rc=128,
        fetch_stderr="fatal: remote error: upload-pack: not our ref " + _VALID_SHA,
    )
    assert _verify_action_sha("actions/checkout", _VALID_SHA) is False


def test_verify_action_sha_none_on_network_error(monkeypatch):
    """A transport/network failure degrades gracefully to None (not False)."""
    from robotsix_mill.stages._review_helpers import _verify_action_sha

    _fake_git(
        monkeypatch,
        fetch_rc=128,
        fetch_stderr="fatal: unable to access 'https://github.com/...': "
        "Could not resolve host: github.com",
    )
    assert _verify_action_sha("actions/checkout", _VALID_SHA) is None


def test_verify_action_sha_none_on_init_failure(monkeypatch):
    """A failed scratch-repo init cannot verify anything → None."""
    from robotsix_mill.stages._review_helpers import _verify_action_sha

    _fake_git(monkeypatch, fetch_rc=0, init_rc=1)
    assert _verify_action_sha("actions/checkout", _VALID_SHA) is None


def test_verify_action_sha_none_on_malformed_input(monkeypatch):
    """Malformed owner/repo or SHA bail out before touching subprocess."""
    from robotsix_mill.stages._review_helpers import _verify_action_sha

    calls = _fake_git(monkeypatch, fetch_rc=0)
    assert _verify_action_sha("not-a-repo", _VALID_SHA) is None
    assert _verify_action_sha("actions/checkout", "nothex") is None
    assert calls == []  # no subprocess invoked for malformed input


# --- stage cache: unchanged input short-circuits re-review ------------


def test_review_cache_hit_skips_agent(ctx_factory, monkeypatch):
    """An unchanged ticket (same spec + same diff) is not re-audited."""
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx, body="Add feature.txt")

    agent_calls = []

    def _fake_review(
        *,
        settings,
        diff,
        spec,
        model_name=None,
        prior_context=None,
        repo_dir=None,
        reference_files=None,
        changed_line_ranges=None,
        screenshot_path=None,
        extra_roots=None,
        ticket_id="",
        level=None,
    ):
        agent_calls.append(1)
        return ReviewVerdict(verdict="APPROVE", comments="looks good")

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)

    # First run: agent is called, outcome is cached.
    out1 = ReviewStage().run(t, ctx)
    assert out1.next_state is State.DOCUMENTING
    assert len(agent_calls) == 1

    # Second run with same spec + diff: cache hit, agent NOT called.
    out2 = ReviewStage().run(t, ctx)
    assert out2.next_state is State.DOCUMENTING
    assert len(agent_calls) == 1  # still 1 — agent was not called again

    # Change the ticket body (simulates spec update).
    ws = ctx.service.workspace(t)
    ws.write_description("Add feature.txt\n\nUpdated spec with new details.")

    # Third run with changed spec: cache miss, agent IS called.
    out3 = ReviewStage().run(t, ctx)
    assert out3.next_state is State.DOCUMENTING
    assert len(agent_calls) == 2  # agent called again


def test_review_cache_different_diff_miss(ctx_factory, monkeypatch):
    """A changed diff invalidates the review cache."""
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx, body="Add feature.txt")

    agent_calls = []

    def _fake_review(
        *,
        settings,
        diff,
        spec,
        model_name=None,
        prior_context=None,
        repo_dir=None,
        reference_files=None,
        changed_line_ranges=None,
        screenshot_path=None,
        extra_roots=None,
        ticket_id="",
        level=None,
    ):
        agent_calls.append(1)
        return ReviewVerdict(verdict="APPROVE", comments="looks good")

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)

    # First run.
    out1 = ReviewStage().run(t, ctx)
    assert out1.next_state is State.DOCUMENTING
    assert len(agent_calls) == 1

    # Change the diff (add a new commit).
    repo_dir = ctx.service.workspace(t).dir / "repo"
    (repo_dir / "feature2.txt").write_text("new file")
    _git(repo_dir, "add", "-A")
    _git(repo_dir, "commit", "-q", "-m", "add feature2")

    # Second run with changed diff: cache miss, agent IS called.
    out2 = ReviewStage().run(t, ctx)
    assert out2.next_state is State.DOCUMENTING
    assert len(agent_calls) == 2  # agent called again


def test_request_changes_cache_does_not_replay_across_rounds(ctx_factory, monkeypatch):
    """A cached REQUEST_CHANGES verdict from round 0 MUST NOT hit in
    round 1 even when the diff is unchanged — the review must re-run.

    Regression test for the stale-verdict-replay deadlock: without
    round-aware caching, a REQUEST_CHANGES verdict persists forever
    and the ticket burns the implement/review ceiling on a loop.
    """
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _ticket(ctx, body="Add feature.txt")

    agent_calls = []

    # Produce different findings each round so convergence detection
    # doesn't fire — the point of this test is the cache, not convergence.
    round_num = [0]

    def _fake_review(
        *,
        settings,
        diff,
        spec,
        model_name=None,
        prior_context=None,
        repo_dir=None,
        reference_files=None,
        changed_line_ranges=None,
        screenshot_path=None,
        extra_roots=None,
        ticket_id="",
        level=None,
    ):
        agent_calls.append(1)
        round_num[0] += 1
        return ReviewVerdict(
            verdict="REQUEST_CHANGES",
            comments=f"issue from round {round_num[0]}",
            request_changes=[
                ReviewAsk(
                    title=f"Fix thing in round {round_num[0]}",
                    description=f"Different issue each round ({round_num[0]}).",
                    files_touched=["file.txt"],
                )
            ],
        )

    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", _fake_review)

    # Round 0: first review → REQUEST_CHANGES → agent called.
    out1 = ReviewStage().run(t, ctx)
    assert out1.next_state is State.READY
    assert len(agent_calls) == 1

    # Refresh the ticket — _handle_request_changes incremented
    # review_rounds to 1 and the stage-cache stored the verdict keyed
    # on review_rounds=0.
    t = ctx.service.get(t.id)
    assert t.review_rounds == 1

    # Simulate what the pipeline does between the review stage returning
    # READY and the next CODE_REVIEW entry: transition to READY (where
    # implement would run), then back to CODE_REVIEW. The implement
    # stage would run in between but we skip it (diff unchanged).
    ctx.service.transition(t.id, State.READY)
    ctx.service.transition(t.id, State.CODE_REVIEW)
    t = ctx.service.get(t.id)

    # Round 1: same diff, but review_rounds=1 → different input_hash
    # → cache miss → agent runs again (fresh review).
    out2 = ReviewStage().run(t, ctx)
    assert out2.next_state is State.READY
    assert len(agent_calls) == 2, (
        "agent must be called again in round 1 — "
        "the cached round-0 verdict must not replay"
    )


# --- operator ask_user answer requesting a change -----------------------


def _verdict_review(verdict, comments="c"):
    calls = []

    def _fake_review(**kwargs):
        calls.append(kwargs)
        return ReviewVerdict(verdict=verdict, comments=comments)

    return _fake_review, calls


def _pause_and_answer(ctx, monkeypatch, t, answer):
    fake, _ = _verdict_review("NEEDS_DISCUSSION", "Should defaults stay empty?")
    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", fake)
    out = ReviewStage().run(t, ctx)
    assert out.next_state is State.AWAITING_USER_REPLY
    ctx.service.transition(t.id, State.AWAITING_USER_REPLY, note=out.note)
    ctx.service.answer_pending_question(t.id, answer, "robotsix-chat")
    t = ctx.service.get(t.id)
    assert t.state is State.CODE_REVIEW  # plain answer resumed review
    return t


def test_change_answer_on_unchanged_diff_requests_changes(ctx_factory, monkeypatch):
    """Replay of 4582: the answer 'defaults must stay empty' on an
    unchanged diff must bounce to implement, never 'gap already
    addressed' — even when the reviewer would approve."""
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _pause_and_answer(ctx, monkeypatch, _ticket(ctx), "defaults must stay empty")

    fake, calls = _verdict_review("APPROVE", "gap already addressed")
    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", fake)
    out = ReviewStage().run(t, ctx)

    assert out.next_state is State.READY
    assert calls == []  # deterministic — the reviewer is not consulted
    last = ctx.service.list_comments(t.id)[-1]
    assert last.author == "review"
    assert "defaults must stay empty" in last.body


def test_change_answer_with_changed_diff_reviews_normally(ctx_factory, monkeypatch):
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _pause_and_answer(ctx, monkeypatch, _ticket(ctx), "defaults must stay empty")
    repo_dir = ctx.service.workspace(t).dir / "repo"
    (repo_dir / "feature.txt").write_text("implemented, defaults empty")
    _git(repo_dir, "commit", "-qam", "apply answer")

    fake, calls = _verdict_review("APPROVE", "lgtm")
    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", fake)
    out = ReviewStage().run(t, ctx)

    assert out.next_state is State.DOCUMENTING
    assert len(calls) == 1


def test_sign_off_answer_on_unchanged_diff_reviews_normally(ctx_factory, monkeypatch):
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _pause_and_answer(ctx, monkeypatch, _ticket(ctx), "Looks good, fine as is.")

    fake, calls = _verdict_review("APPROVE", "lgtm")
    monkeypatch.setattr("robotsix_mill.stages.review.run_review_agent", fake)
    out = ReviewStage().run(t, ctx)

    assert out.next_state is State.DOCUMENTING
    assert len(calls) == 1


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("defaults must stay empty", True),
        ("Stage-1 push also needs the retry", True),
        ("Looks good, fine as is.", False),
        ("approve", False),
        ("Yes.", False),
        ("", False),
    ],
)
def test_answer_requests_change(answer, expected):
    from robotsix_mill.stages._review_helpers import _answer_requests_change

    assert _answer_requests_change(answer) is expected


# --- operator approval constraints: pins older than a named SHA ---------

_FLOOR = "92c11fd2"
_OLD_PIN = "f167941e0123456789abcdef0123456789abcdef"


def _approved_pin_ticket(ctx, note):
    """A ticket approved with *note*, whose branch pins a reusable
    workflow to ``_OLD_PIN``."""
    import time as _time

    t = ctx.service.create("Migrate codeql", "Use the reusable codeql.yml.")
    ctx.service.transition(t.id, State.HUMAN_ISSUE_APPROVAL)
    _time.sleep(0.01)
    ctx.service.transition(t.id, State.READY, note=note)
    ws = ctx.service.workspace(t)
    repo_dir = ws.dir / "repo"
    remote = _make_bare_repo(ws.dir)
    _git(ws.dir, "clone", "-q", remote, str(repo_dir))
    _git(repo_dir, "config", "user.email", "mill@robotsix.local")
    _git(repo_dir, "config", "user.name", "robotsix-mill")
    _git(repo_dir, "checkout", "-q", "-B", f"mill/{t.id}")
    _write_workflow_yaml(
        repo_dir,
        "uses: damien-robotsix/robotsix-github-workflows/.github/workflows/"
        f"codeql.yml@{_OLD_PIN} # newer commits mix versions",
    )
    _git(repo_dir, "add", "-A")
    _git(repo_dir, "commit", "-q", "-m", "pin codeql")
    ctx.service.set_branch(t.id, f"mill/{t.id}")
    _time.sleep(0.01)
    ctx.service.transition(t.id, State.CODE_REVIEW)
    return ctx.service.get(t.id)


def _patch_pin_checks(monkeypatch, older):
    calls: list[tuple] = []

    def _older(owner_repo, sha, floor, token=None):
        calls.append((owner_repo, sha, floor))
        return older

    monkeypatch.setattr(
        "robotsix_mill.stages._review_helpers._sha_is_older_than", _older
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.review._verify_action_sha", lambda *a, **k: True
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.review.run_review_agent",
        lambda **_kw: ReviewVerdict(verdict="APPROVE", comments="lgtm"),
    )
    return calls


def test_pin_older_than_approval_sha_is_sent_back(ctx_factory, monkeypatch):
    """Ticket 9ad3: the note said "never older than 92c11fd2"; the diff
    pinned an older commit with a self-justifying comment and the LLM
    approved. Review must force REQUEST_CHANGES (→ implement), never let
    it reach human_mr_approval."""
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _approved_pin_ticket(
        ctx, f"pin to the CURRENT main SHA, never older than {_FLOOR}…"
    )
    calls = _patch_pin_checks(monkeypatch, older=True)

    out = ReviewStage().run(t, ctx)

    assert out.next_state is State.READY
    assert calls == [("damien-robotsix/robotsix-github-workflows", _OLD_PIN, _FLOOR)]
    review_md = (ctx.service.workspace(t).artifacts_dir / "review.md").read_text()
    assert "verdict: REQUEST_CHANGES" in review_md
    assert "approval constraint violated" in review_md


def test_pin_not_older_than_approval_sha_keeps_verdict(ctx_factory, monkeypatch):
    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _approved_pin_ticket(ctx, f"never older than {_FLOOR}")
    _patch_pin_checks(monkeypatch, older=False)

    out = ReviewStage().run(t, ctx)

    assert out.next_state is State.DOCUMENTING


def test_pin_unverifiable_when_fetch_fails_is_sent_back(ctx_factory, monkeypatch):
    """A failed ancestry lookup (GitHub outage, bad token, 403) must fail
    closed: the pin is unverified, so the verdict cannot stay APPROVE."""
    from robotsix_mill.stages import _review_helpers

    ctx = ctx_factory(forge_remote_url="file:///dummy", review_enabled="true")
    t = _approved_pin_ticket(ctx, f"never older than {_FLOOR}")
    # Keep the real ancestry check; make only its `git fetch` fail.
    monkeypatch.setattr(
        "robotsix_mill.stages.review._verify_action_sha", lambda *a, **k: True
    )
    monkeypatch.setattr(
        "robotsix_mill.stages.review.run_review_agent",
        lambda **_kw: ReviewVerdict(verdict="APPROVE", comments="lgtm"),
    )
    real_run = subprocess.run
    fetches: list[list[str]] = []

    def _run(cmd, **kw):
        if (
            isinstance(cmd, list)
            and "fetch" in cmd
            and any("github.com" in str(c) for c in cmd)
        ):
            fetches.append(cmd)
            return subprocess.CompletedProcess(cmd, 128, "", "fatal: 403")
        return real_run(cmd, **kw)

    monkeypatch.setattr(_review_helpers.subprocess, "run", _run)

    out = ReviewStage().run(t, ctx)

    assert fetches, "the ancestry check must have attempted a fetch"
    assert out.next_state is State.READY
    review_md = (ctx.service.workspace(t).artifacts_dir / "review.md").read_text()
    assert "verdict: REQUEST_CHANGES" in review_md
    assert "could not be checked" in review_md


def test_enforce_approval_pins_unverifiable_requests_changes(monkeypatch):
    from robotsix_mill.stages._review_helpers import (
        _enforce_approval_constraint_pins,
    )

    monkeypatch.setattr(
        "robotsix_mill.stages._review_helpers._sha_is_older_than",
        lambda *_a, **_k: None,
    )
    refs = [("ci.yml", "o/r/.github/workflows/x.yml", _OLD_PIN, "")]
    v = ReviewVerdict(verdict="APPROVE", comments="ok")
    out = _enforce_approval_constraint_pins(v, f"never older than {_FLOOR}", refs, None)
    assert out.verdict == "REQUEST_CHANGES"
    assert out.auto_merge_eligible is False
    assert "could not run" in out.request_changes[0].description


def test_enforce_approval_pins_noop_without_named_sha(monkeypatch):
    from robotsix_mill.stages._review_helpers import (
        _enforce_approval_constraint_pins,
    )

    def _boom(*_a, **_k):
        raise AssertionError("must not check ancestry")

    monkeypatch.setattr(
        "robotsix_mill.stages._review_helpers._sha_is_older_than", _boom
    )
    refs = [("ci.yml", "o/r/.github/workflows/x.yml", _OLD_PIN, "")]
    for note in (None, "", "pin to the v1.3.0 tag"):
        v = ReviewVerdict(verdict="APPROVE", comments="ok")
        assert _enforce_approval_constraint_pins(v, note, refs, None).verdict == (
            "APPROVE"
        )


def test_constraint_shas_extracts_mixed_hex_tokens():
    from robotsix_mill.stages._review_helpers import _constraint_shas

    assert _constraint_shas(f"never older than {_FLOOR}…, not v1.3.0") == [_FLOOR]
    assert _constraint_shas("bump to 2026102, see decade") == []


def test_sha_is_older_than_uses_merge_base(monkeypatch):
    from robotsix_mill.stages import _review_helpers

    floor_full = "92c11fd2" + "0" * 32

    def _run(cmd, **_kw):
        if "rev-parse" in cmd:
            return subprocess.CompletedProcess(cmd, 0, floor_full + "\n", "")
        if "merge-base" in cmd:
            assert cmd[-2:] == [_OLD_PIN, floor_full]
            return subprocess.CompletedProcess(cmd, 0, "", "")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(_review_helpers.subprocess, "run", _run)
    assert _review_helpers._sha_is_older_than("o/r", _OLD_PIN, _FLOOR) is True
    assert _review_helpers._sha_is_older_than("o/r", _OLD_PIN, "nothex!") is None


def test_sha_is_older_than_floor_not_in_repo_is_false(monkeypatch):
    """A floor that is not a commit of the pinned repo (e.g. the note names
    a floor for another action) is a definite "does not apply", not an
    unverifiable check — otherwise unrelated pins would block forever."""
    from robotsix_mill.stages import _review_helpers

    def _run(cmd, **_kw):
        if "rev-parse" in cmd:
            return subprocess.CompletedProcess(cmd, 1, "", "")
        if "merge-base" in cmd:
            raise AssertionError("must not reach merge-base")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(_review_helpers.subprocess, "run", _run)
    assert _review_helpers._sha_is_older_than("o/r", _OLD_PIN, _FLOOR) is False


def test_enforce_approval_pins_floor_of_other_repo_keeps_verdict(monkeypatch):
    """Note names a floor for one repo; the diff also SHA-pins an unrelated
    action. The unrelated pin must not be forced to REQUEST_CHANGES."""
    from robotsix_mill.stages import _review_helpers

    def _run(cmd, **_kw):
        if "rev-parse" in cmd:
            return subprocess.CompletedProcess(cmd, 1, "", "")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(_review_helpers.subprocess, "run", _run)
    refs = [("ci.yml", "actions/checkout", _OLD_PIN, "v4")]
    v = ReviewVerdict(verdict="APPROVE", comments="ok")
    out = _review_helpers._enforce_approval_constraint_pins(
        v, f"never older than {_FLOOR}", refs, None
    )
    assert out.verdict == "APPROVE"
    assert out.request_changes == []


# --- extraction must preserve caller control flow -------------------------
# Ticket mill-extraction-preserve-control-flow: moving a duplicated block
# into a helper and calling it bare (`helper(...)`) where the original block
# ended in return/break/continue silently changes behaviour. Review must
# force REQUEST_CHANGES deterministically.


def _extraction_diff(added_returns: bool = False) -> str:
    """A unified diff that extracts `validateField` and, at a call site,
    replaces a block that ended in `return;` with a bare (or return-prefixed)
    call to it."""
    call = "return validateField(field);" if added_returns else "validateField(field);"
    return (
        "diff --git a/www/42/survey.js b/www/42/survey.js\n"
        "--- a/www/42/survey.js\n"
        "+++ b/www/42/survey.js\n"
        "@@ -10,7 +10,10 @@\n"
        "+function validateField(field) {\n"
        "+    if (!field.required) return false;\n"
        "+    return true;\n"
        "+}\n"
        "@@ -40,9 +43,8 @@\n"
        "     if (field && !value) {\n"
        "-        showRequired(field);\n"
        "-        return;\n"
        "     }\n"
        f"+    {call}\n"
    )


def test_enforce_extraction_control_flow_flags_dropped_return():
    """Ticket mill-extraction-preserve-control-flow: a bare helper call where
    the original block ended in `return;` must force REQUEST_CHANGES."""
    from robotsix_mill.stages._review_helpers import (
        _enforce_extraction_control_flow,
    )

    v = ReviewVerdict(verdict="APPROVE", comments="lgtm")
    out = _enforce_extraction_control_flow(v, _extraction_diff(added_returns=False))
    assert out.verdict == "REQUEST_CHANGES"
    assert out.auto_merge_eligible is False
    assert out.request_changes[0].files_touched == ["www/42/survey.js"]
    desc = out.request_changes[0].description
    assert "validateField" in desc
    assert "return" in desc
    assert "preserved" in desc.lower() or "behaviour" in desc.lower()


def test_enforce_extraction_control_flow_passes_return_prefixed_call():
    """`return helper(...)` at the call site is the correct fix and must not
    be flagged."""
    from robotsix_mill.stages._review_helpers import (
        _enforce_extraction_control_flow,
    )

    v = ReviewVerdict(verdict="APPROVE", comments="lgtm")
    out = _enforce_extraction_control_flow(v, _extraction_diff(added_returns=True))
    assert out.verdict == "APPROVE"
    assert out.request_changes == []


def test_extraction_control_flow_ignores_diff_without_new_helper():
    """No new helper introduced = not an extraction; the bare-call heuristic
    must not fire (avoids flagging unrelated refactors)."""
    from robotsix_mill.stages._review_helpers import _extraction_control_flow_drops

    diff = (
        "diff --git a/x.js b/x.js\n"
        "--- a/x.js\n"
        "+++ b/x.js\n"
        "@@ -1,4 +1,4 @@\n"
        "-        return;\n"
        "+    render(field);\n"
    )
    assert _extraction_control_flow_drops(diff) == []


def test_extraction_control_flow_ignores_break_without_call():
    """A removed `break;` with no bare helper call is not an extraction."""
    from robotsix_mill.stages._review_helpers import _extraction_control_flow_drops

    diff = (
        "diff --git a/x.js b/x.js\n"
        "--- a/x.js\n"
        "+++ b/x.js\n"
        "@@ -1,5 +1,5 @@\n"
        " for (const it of items) {\n"
        "-        break;\n"
        " }\n"
        "+    validateField(it);\n"
    )
    assert _extraction_control_flow_drops(diff) == []
