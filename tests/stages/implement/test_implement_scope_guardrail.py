import json
import subprocess
from pathlib import Path

import pytest

from robotsix_mill.agents import coding
from robotsix_mill.core.states import State
from robotsix_mill.scm.vcs import git_ops
from robotsix_mill.stages.implement import ImplementStage
from tests.stages.implement.conftest import (
    _clone_repo_to,
    _fake_agent,
    _git,
    _ticket,
    _write_file_map,
    make_bare_repo,
)

# --- unit tests for _run_scope_guardrail --------------------------------


def test_run_scope_guardrail_triage_disabled_blocks(ctx_factory, tmp_path, monkeypatch):
    """scope_triage_enabled=False: any out-of-scope ADDED file → BLOCKED
    via the deterministic stray-file gate (before triage is even
    consulted)."""
    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(
        forge_remote_url=remote,
        test_command="true",
        scope_triage_enabled="false",
    )
    t = _ticket(ctx)
    # file_map only allows "a.txt"
    _write_file_map(ctx, t, "a.txt")

    # Write out-of-scope file to the repo so git_ops.changed_files
    # sees it as a change from origin/main.
    repo = ctx.service.workspace(t).dir / "repo"
    _clone_repo_to(ctx, remote, repo)
    (repo / "b.txt").write_text("out of scope")
    # Commit so that changed_files detects it against origin/main
    # (changed_files uses diff between HEAD and origin/<target>).
    _git(repo, "add", "b.txt")
    _git(repo, "commit", "-q", "-m", "wip")
    # Write file_map.json so the guardrail has a scope to enforce.
    ws = ctx.service.workspace(t)
    (ws.artifacts_dir / "file_map.json").write_text(
        '[{"file": "a.txt", "note": "only a.txt"}]',
        encoding="utf-8",
    )
    settings = ctx.settings

    result = ImplementStage._run_scope_guardrail(
        ctx,
        t,
        repo,
        f"mill/{t.id}",
        summary="agent summary",
        ref_files=None,
        file_map={"a.txt"},
        settings=settings,
        spec="add a.txt",
        current_feedback=None,
    )

    assert result.action == "return"
    assert result.outcome is not None
    assert result.outcome.next_state is State.BLOCKED
    assert "stray-file gate" in result.outcome.note
    assert "b.txt" in result.outcome.note


# --- stray-file gate (deterministic added-file check) ---------------------


def test_stray_file_gate_blocks_unknown_added_file(ctx_factory, tmp_path):
    """An added (committed) file in neither the ticket scope nor the
    generated-artifact allowlist is a stray → the gate BLOCKs for human
    review (never delivered, never silently reverted)."""
    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(forge_remote_url=remote, test_command="true")
    t = _ticket(ctx)
    _write_file_map(ctx, t, "a.txt")

    repo = ctx.service.workspace(t).dir / "repo"
    _clone_repo_to(ctx, remote, repo)
    (repo / "stray.txt").write_text("nobody asked for this")
    _git(repo, "add", "stray.txt")
    _git(repo, "commit", "-q", "-m", "wip stray")

    result = ImplementStage._run_scope_guardrail(
        ctx,
        t,
        repo,
        f"mill/{t.id}",
        summary="agent summary",
        ref_files=None,
        file_map={"a.txt"},
        settings=ctx.settings,
        spec="add a.txt",
        current_feedback=None,
    )

    assert result.action == "return"
    assert result.outcome is not None
    assert result.outcome.next_state is State.BLOCKED
    assert "stray-file gate" in result.outcome.note
    assert "stray.txt" in result.outcome.note


def test_stray_file_gate_allowlists_doc_result_byproduct(ctx_factory, tmp_path):
    """The doc agent's ``_doc_result.json`` run-report byproduct is in the
    generated-artifact allowlist, so an added file by that name is never
    flagged as an unclaimed/stray file (observed leak: robotsix-llmio
    PR #776, 2026-11-27, which failed the baseline modules-drift job)."""
    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(forge_remote_url=remote, test_command="true")
    t = _ticket(ctx)
    _write_file_map(ctx, t, "a.txt")

    repo = ctx.service.workspace(t).dir / "repo"
    _clone_repo_to(ctx, remote, repo)
    (repo / "a.txt").write_text("in scope")
    (repo / "_doc_result.json").write_text(
        json.dumps({"user_facing": True, "summary": "updated docs"})
    )
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "wip doc byproduct")

    result = ImplementStage._run_scope_guardrail(
        ctx,
        t,
        repo,
        f"mill/{t.id}",
        summary="agent summary",
        ref_files=None,
        file_map={"a.txt"},
        settings=ctx.settings,
        spec="add a.txt",
        current_feedback=None,
    )

    assert result.action == "skip_iteration"
    # The allowlisted byproduct is kept on disk (generated artifact), not
    # deleted or BLOCKed.
    assert (repo / "_doc_result.json").exists()


def test_stray_file_gate_deletes_mill_state_none_and_proceeds(ctx_factory, tmp_path):
    """The observed leak shape — a root-level file literally named ``none``
    carrying the implementer's summary/memory JSON envelope — is deleted
    and re-verified: the gate returns a proceed (skip_iteration) result and
    the file is gone from the working tree/index.  Never delivered."""
    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(forge_remote_url=remote, test_command="true")
    t = _ticket(ctx)
    _write_file_map(ctx, t, "a.txt")

    repo = ctx.service.workspace(t).dir / "repo"
    _clone_repo_to(ctx, remote, repo)
    (repo / "none").write_text(
        json.dumps(
            {
                "summary": "did the thing",
                "updated_memory": "…",
                "reference_files": ["README.md"],
                "no_change_needed": False,
                "deferred_spec_items": [],
            },
            indent=2,
        )
    )
    _git(repo, "add", "none")
    _git(repo, "commit", "-q", "-m", "leak")

    result = ImplementStage._run_scope_guardrail(
        ctx,
        t,
        repo,
        f"mill/{t.id}",
        summary="agent summary",
        ref_files=None,
        file_map={"a.txt"},
        settings=ctx.settings,
        spec="add a.txt",
        current_feedback=None,
    )

    assert result.action == "skip_iteration"
    assert not (repo / "none").exists()
    notes = [ev.note for ev in ctx.service.history(t.id) if ev.note]
    assert any("stray-file gate" in n and "`none`" in n for n in notes)


def test_stray_file_gate_envelope_hit_spares_scope_covered_file(ctx_factory, tmp_path):
    """The envelope backstop must NOT delete a file the ticket scope
    covers: such a file is legitimate work whose content merely quotes the
    envelope's generic keys (a chat/conversation schema, a doc describing
    the mill's own envelope).  Since the gate runs BEFORE any scope-triage
    LLM, a scope-covered file can never have been leak-blessed — deleting
    it would silently drop a real deliverable.  The gate proceeds and the
    file survives."""
    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(forge_remote_url=remote, test_command="true")
    t = _ticket(ctx)
    _write_file_map(ctx, t, "chat/schema.py")

    repo = ctx.service.workspace(t).dir / "repo"
    _clone_repo_to(ctx, remote, repo)
    (repo / "chat").mkdir()
    (repo / "chat" / "schema.py").write_text(
        "# Conversation payload schema — field names collide with the\n"
        "# mill's implement envelope keys but this is real repo work.\n"
        "SCHEMA = {\n"
        '    "summary": "the chat summary",\n'
        '    "new_messages": ["a"],\n'
        '    "conversation_state": "open",\n'
        '    "reference_files": ["chat/threads/1.json"],\n'
        "}\n"
    )
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "wip in-scope schema")

    result = ImplementStage._run_scope_guardrail(
        ctx,
        t,
        repo,
        f"mill/{t.id}",
        summary="agent summary",
        ref_files=None,
        file_map={"chat/schema.py"},
        settings=ctx.settings,
        spec="add a chat/schema.py conversation payload schema",
        current_feedback=None,
    )

    assert result.action == "skip_iteration"
    assert (repo / "chat" / "schema.py").exists()


def test_stray_file_gate_envelope_hit_ignores_allowlist(ctx_factory, tmp_path):
    """The envelope backstop fires even when a path-based allowlist entry
    would have covered the file: an added ``uv.lock`` whose content carries
    the implement envelope is still deleted, never shipped."""
    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(forge_remote_url=remote, test_command="true")
    t = _ticket(ctx)
    _write_file_map(ctx, t, "a.txt")

    repo = ctx.service.workspace(t).dir / "repo"
    _clone_repo_to(ctx, remote, repo)
    (repo / "uv.lock").write_text(
        json.dumps(
            {
                "summary": "leak",
                "updated_memory": "leak",
                "reference_files": ["leak"],
                "no_change_needed": True,
            }
        )
    )
    _git(repo, "add", "uv.lock")
    _git(repo, "commit", "-q", "-m", "leak in allowlisted name")

    result = ImplementStage._run_scope_guardrail(
        ctx,
        t,
        repo,
        f"mill/{t.id}",
        summary="agent summary",
        ref_files=None,
        file_map={"a.txt"},
        settings=ctx.settings,
        spec="add a.txt",
        current_feedback=None,
    )

    assert result.action == "skip_iteration"
    assert not (repo / "uv.lock").exists()


def test_stray_file_gate_allows_spec_cited_and_lockfile(
    ctx_factory, tmp_path, monkeypatch
):
    """Added files ARE allowed when the spec cites them (by path or by the
    mechanical command that writes them) — the gate only rejects files
    nothing in the ticket asked for."""
    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(forge_remote_url=remote, test_command="true")
    t = _ticket(ctx)
    _write_file_map(ctx, t, "a.txt")

    repo = ctx.service.workspace(t).dir / "repo"
    _clone_repo_to(ctx, remote, repo)
    (repo / "a.txt").write_text("in scope")
    (repo / "b.txt").write_text("cited verbatim in the spec")
    (repo / "uv.lock").write_text('version = 1\n[[package]]\nname = "x"\n')
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "wip in-scope")

    import robotsix_mill.agents.scope_triage as scope_triage_mod

    monkeypatch_calls = []

    def _fake_triage(*_args, **_kwargs):
        monkeypatch_calls.append(1)
        # The spec-cited file is folded into scope; the lockfile is
        # command-implied.  Nothing should remain for the LLM.
        raise AssertionError("no files should reach scope-triage here")

    monkeypatch.setattr(scope_triage_mod, "run_scope_triage_agent", _fake_triage)

    result = ImplementStage._run_scope_guardrail(
        ctx,
        t,
        repo,
        f"mill/{t.id}",
        summary="agent summary",
        ref_files=None,
        file_map={"a.txt"},
        settings=ctx.settings,
        spec="Update `a.txt`, `b.txt`, then run `uv lock`.",
        current_feedback=None,
    )

    assert result.action == "skip_iteration"
    assert monkeypatch_calls == []


def test_stray_file_gate_fires_with_empty_file_map(ctx_factory, tmp_path):
    """An empty file_map must not re-open the leak hole: the gate still
    runs, judging added files against the spec body + allowlist only."""
    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(forge_remote_url=remote, test_command="true")
    t = _ticket(ctx)

    repo = ctx.service.workspace(t).dir / "repo"
    _clone_repo_to(ctx, remote, repo)
    (repo / "none").write_text(
        json.dumps(
            {
                "summary": "s",
                "updated_memory": "m",
                "reference_files": ["r"],
                "no_change_needed": False,
            }
        )
    )
    _git(repo, "add", "none")
    _git(repo, "commit", "-q", "-m", "leak with no file_map")

    result = ImplementStage._run_scope_guardrail(
        ctx,
        t,
        repo,
        f"mill/{t.id}",
        summary="agent summary",
        ref_files=None,
        file_map=None,
        settings=ctx.settings,
        spec="add a.txt",
        current_feedback=None,
    )

    assert result.action == "skip_iteration"
    assert not (repo / "none").exists()


def test_stray_file_gate_blocks_resumed_committed_stray(ctx_factory, tmp_path):
    """A stray committed by a PRIOR pass (only in HEAD vs the merge base)
    is caught and removed on the resumed pass; the staged deletion lands
    in this pass's finalize commit."""
    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(forge_remote_url=remote, test_command="true")
    t = _ticket(ctx)
    _write_file_map(ctx, t, "a.txt")

    repo = ctx.service.workspace(t).dir / "repo"
    _clone_repo_to(ctx, remote, repo)
    branch = f"mill/{t.id}"
    git_ops.create_branch(repo, branch)
    # Prior pass committed an accidental root-level state file.
    (repo / "none").write_text(
        json.dumps({"summary": "s", "updated_memory": "m", "new_messages": "x"})
    )
    git_ops.commit_all(repo, "prior wip [WIP]")
    git_ops.checkout(repo, branch)

    result = ImplementStage._run_scope_guardrail(
        ctx,
        t,
        repo,
        branch,
        summary="agent summary",
        ref_files=None,
        file_map={"a.txt"},
        settings=ctx.settings,
        spec="add a.txt",
        current_feedback=None,
    )

    assert result.action == "skip_iteration"
    # Removed from the working tree; the deletion is staged for finalize.
    assert not (repo / "none").exists()


def test_run_scope_guardrail_dedup_guard_suppresses_duplicate_reject(
    ctx_factory,
    tmp_path,
    monkeypatch,
):
    """When all out-of-scope files were already REJECTed in prior history
    events, the dedup guard fires → skip_iteration WITHOUT shipping: the
    re-created MODIFIED file is cleaned from the tree and NOT added to
    file_map. (An ADDED out-of-scope file is instead caught earlier by the
    deterministic stray-file gate, so this feature is exercised with a
    tracked-modified file.)
    v1: the source of truth for the REJECT seed is a step event, not
    a comment (scope-triage no longer comments)."""
    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(
        forge_remote_url=remote,
        test_command="true",
    )
    t = _ticket(ctx)
    _write_file_map(ctx, t, "a.txt")

    # Seed a prior scope-triage REJECT history event naming b.txt.
    ctx.service.add_step_event(
        t.id,
        "scope-triage REJECT: prior run — out-of-scope: `b.txt`",
    )

    repo = ctx.service.workspace(t).dir / "repo"
    _clone_repo_to(ctx, remote, repo)
    # Seed b.txt on origin/main so the re-created copy is a MODIFICATION
    # (added copies are owned by the stray-file gate, not this dedup path).
    (repo / "b.txt").write_text("original\n")
    _git(repo, "add", "b.txt")
    _git(repo, "commit", "-q", "-m", "seed b.txt")
    _git(repo, "push", "origin", "main")
    (repo / "b.txt").write_text("out of scope again\n")
    _git(repo, "add", "b.txt")
    _git(repo, "commit", "-q", "-m", "wip")
    ws = ctx.service.workspace(t)
    (ws.artifacts_dir / "file_map.json").write_text(
        '[{"file": "a.txt", "note": "only a.txt"}]',
        encoding="utf-8",
    )
    settings = ctx.settings

    # Mock the scope-triage agent to return REJECT (the dedup guard
    # should intercept before this matters, but the agent is called).
    import robotsix_mill.agents.scope_triage as scope_triage_mod
    from robotsix_mill.agents.scope_triage import ScopeTriageVerdict

    def _fake_triage(
        *, settings, ticket_spec, file_map, out_of_scope_files, diff_summaries
    ):
        return ScopeTriageVerdict(
            action="REJECT",
            justification="Still out of scope",
            expand_files=[],
        )

    monkeypatch.setattr(scope_triage_mod, "run_scope_triage_agent", _fake_triage)

    result = ImplementStage._run_scope_guardrail(
        ctx,
        t,
        repo,
        f"mill/{t.id}",
        summary="agent summary",
        ref_files=None,
        file_map={"a.txt"},
        settings=settings,
        spec="add a.txt",
        current_feedback=None,
    )

    assert result.action == "skip_iteration"
    # The dedup guard must NOT ship the re-created file: b.txt stays out
    # of file_map and is cleaned back out of the working tree (restored
    # to its origin/main content — a tracked file is reverted, not deleted).
    assert result.file_map is not None
    assert "b.txt" not in result.file_map
    assert result.feedback is None
    assert "b.txt" not in git_ops.changed_files(repo, "main")
    assert (repo / "b.txt").read_text() == "original\n"


def _reject_triage(
    *, settings, ticket_spec, file_map, out_of_scope_files, diff_summaries
):
    from robotsix_mill.agents.scope_triage import ScopeTriageVerdict

    return ScopeTriageVerdict(
        action="REJECT",
        justification="Unrelated scope creep",
        expand_files=[],
    )


def test_run_scope_guardrail_reject_cleans_modified_tracked(
    ctx_factory, tmp_path, monkeypatch
):
    """A first-time REJECT removes the out-of-scope MODIFIED tracked files
    from the tree before finalize commits (an added file would instead be
    caught earlier by the deterministic stray-file gate): a tracked
    modification (restored to origin) is absent from the diff vs origin
    afterwards, while the in-scope change survives."""
    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(forge_remote_url=remote, test_command="true")
    t = _ticket(ctx)
    _write_file_map(ctx, t, "a.txt")

    repo = ctx.service.workspace(t).dir / "repo"
    _clone_repo_to(ctx, remote, repo)
    # Seed a second tracked file on origin/main so it can be MODIFIED
    # (out-of-scope) rather than added — added files are now owned by the
    # stray-file gate, not scope-triage REJECT.
    (repo / "vendored.py").write_text("original vendored tree\n")
    _git(repo, "add", "vendored.py")
    _git(repo, "commit", "-q", "-m", "seed vendored.py")
    _git(repo, "push", "origin", "main")
    # In-scope change + out-of-scope (tracked-modified README.md,
    # tracked-modified vendored.py), WIP-committed.
    (repo / "a.txt").write_text("in scope")
    (repo / "README.md").write_text("out of scope edit")
    (repo / "vendored.py").write_text("modified out of scope\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "wip")

    ws = ctx.service.workspace(t)
    (ws.artifacts_dir / "file_map.json").write_text(
        '[{"file": "a.txt", "note": "only a.txt"}]', encoding="utf-8"
    )

    import robotsix_mill.agents.scope_triage as scope_triage_mod

    monkeypatch.setattr(scope_triage_mod, "run_scope_triage_agent", _reject_triage)

    result = ImplementStage._run_scope_guardrail(
        ctx,
        t,
        repo,
        f"mill/{t.id}",
        summary="agent summary",
        ref_files=None,
        file_map={"a.txt"},
        settings=ctx.settings,
        spec="add a.txt",
        current_feedback=None,
    )

    assert result.action == "return"
    assert result.outcome.next_state is State.READY
    changed = git_ops.changed_files(repo, "main")
    # Out-of-scope paths gone from the diff (restored to origin).
    assert "README.md" not in changed
    assert "vendored.py" not in changed
    # In-scope work preserved.
    assert "a.txt" in changed
    # A REJECT is a send-back with new feedback, not a spec-determined dead
    # end: no spec fingerprint may be persisted, or preflight blocks the
    # very re-run the READY outcome asks for ("spec unchanged since last
    # spec-determined implement attempt").
    implement_md = (ws.artifacts_dir / "implement.md").read_text(encoding="utf-8")
    assert "spec-fingerprint:" not in implement_md


def test_run_scope_guardrail_reject_cleans_resumed_wip_history(
    ctx_factory, tmp_path, monkeypatch
):
    """Resumed-branch case: the rejected file is already in the branch's
    committed history (no unstaged edit). REJECT must scrub it from the
    committed diff vs origin/main, not just the working tree. The rejected
    file is a MODIFIED tracked file — an added file is caught earlier by
    the deterministic stray-file gate instead."""
    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(forge_remote_url=remote, test_command="true")
    t = _ticket(ctx)
    _write_file_map(ctx, t, "a.txt")

    repo = ctx.service.workspace(t).dir / "repo"
    _clone_repo_to(ctx, remote, repo)
    # Seed the to-be-rejected file on origin/main so the branch MODIFIES
    # it (an added copy would be owned by the stray-file gate, which does
    # not consult scope-triage).
    (repo / "vendored.py").write_text("original vendored tree\n")
    _git(repo, "add", "vendored.py")
    _git(repo, "commit", "-q", "-m", "seed vendored.py")
    _git(repo, "push", "origin", "main")
    branch = f"mill/{t.id}"
    git_ops.create_branch(repo, branch)
    # Simulate a prior polluted WIP commit (in-scope + vendored tree).
    (repo / "a.txt").write_text("in scope")
    (repo / "vendored.py").write_text("vendored tree\n")
    git_ops.commit_all(repo, "prior wip [WIP]")
    # Re-checkout to mimic a fresh resume off the committed branch.
    git_ops.checkout(repo, branch)
    assert "vendored.py" in git_ops.changed_files(repo, "main")

    ws = ctx.service.workspace(t)
    (ws.artifacts_dir / "file_map.json").write_text(
        '[{"file": "a.txt", "note": "only a.txt"}]', encoding="utf-8"
    )

    import robotsix_mill.agents.scope_triage as scope_triage_mod

    monkeypatch.setattr(scope_triage_mod, "run_scope_triage_agent", _reject_triage)

    result = ImplementStage._run_scope_guardrail(
        ctx,
        t,
        repo,
        branch,
        summary="agent summary",
        ref_files=None,
        file_map={"a.txt"},
        settings=ctx.settings,
        spec="add a.txt",
        current_feedback=None,
    )

    assert result.action == "return"
    # finalize committed the cleaned tree → no net committed diff for the
    # rejected file vs origin/main.
    net = subprocess.run(
        ["git", "-C", str(repo), "diff", "origin/main...HEAD", "--name-only"],
        capture_output=True,
        text=True,
    ).stdout
    assert "vendored.py" not in net
    assert "a.txt" in net


def test_run_scope_guardrail_spec_cited_file_folded_into_scope(
    ctx_factory, tmp_path, monkeypatch
):
    """A changed file that the file_map.json under-enumerates but the spec
    body names verbatim is folded into the file_map before the diff: it
    never reaches scope-triage (no EXPAND, no split) and the scope check
    passes with the file recorded as in-scope."""
    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(forge_remote_url=remote, test_command="true")
    t = _ticket(ctx)
    _write_file_map(ctx, t, "a.txt")

    repo = ctx.service.workspace(t).dir / "repo"
    _clone_repo_to(ctx, remote, repo)
    # In-scope a.txt plus b.txt, which the spec cites but file_map.json omits.
    (repo / "a.txt").write_text("in scope")
    (repo / "b.txt").write_text("also in scope per spec")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "wip")

    ws = ctx.service.workspace(t)
    (ws.artifacts_dir / "file_map.json").write_text(
        '[{"file": "a.txt", "note": "only a.txt enumerated"}]', encoding="utf-8"
    )

    # scope-triage must NOT be invoked for a spec-cited file.
    import robotsix_mill.agents.scope_triage as scope_triage_mod

    monkeypatch.setattr(
        scope_triage_mod,
        "run_scope_triage_agent",
        lambda **_k: (_ for _ in ()).throw(
            AssertionError("scope-triage must not run for a spec-cited file")
        ),
    )

    result = ImplementStage._run_scope_guardrail(
        ctx,
        t,
        repo,
        f"mill/{t.id}",
        summary="agent summary",
        ref_files=None,
        file_map={"a.txt"},
        settings=ctx.settings,
        spec="Update `a.txt` and `b.txt` as described in the Suggested-fix.",
        current_feedback=None,
    )

    assert result.action == "skip_iteration"
    assert result.file_map is not None
    assert "b.txt" in result.file_map
    # The auto-inclusion is recorded as a step event, not a scope violation.
    notes = [ev.note for ev in ctx.service.history(t.id) if ev.note]
    assert any(n.startswith("scope-triage auto-EXPAND") and "b.txt" in n for n in notes)


# --- .robotsix-mill/config.yaml write-path guard --------------------------


def _seed_repo_settings(ctx, remote, t, base_config: str):
    """Clone, commit *base_config* as .robotsix-mill/config.yaml on
    origin/main, then check out a fresh mill branch. Returns (repo, branch).
    """
    repo = ctx.service.workspace(t).dir / "repo"
    _clone_repo_to(ctx, remote, repo)
    (repo / ".robotsix-mill").mkdir(parents=True, exist_ok=True)
    (repo / ".robotsix-mill" / "config.yaml").write_text(base_config)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "seed repo settings")
    _git(repo, "push", "origin", "main")
    branch = f"mill/{t.id}"
    _git(repo, "checkout", "-q", "-b", branch)
    return repo, branch


def _no_triage(monkeypatch):
    import robotsix_mill.agents.scope_triage as scope_triage_mod

    monkeypatch.setattr(
        scope_triage_mod,
        "run_scope_triage_agent",
        lambda **_k: (_ for _ in ()).throw(
            AssertionError("scope-triage must not be called for this case")
        ),
    )


def test_repo_settings_guard_valid_in_scope_edit_proceeds(
    ctx_factory, tmp_path, monkeypatch
):
    """(a) An in-scope, well-formed edit that ADDS extra_sandbox_packages
    while preserving the existing keys → guard returns None, ticket
    proceeds (no block)."""
    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(forge_remote_url=remote, test_command="true")
    t = _ticket(ctx)
    _write_file_map(ctx, t, ".robotsix-mill/config.yaml")

    repo, branch = _seed_repo_settings(
        ctx, remote, t, "test_command: pytest -q\nlanguages: [python]\n"
    )
    # Add a key while preserving the existing ones.
    (repo / ".robotsix-mill" / "config.yaml").write_text(
        "test_command: pytest -q\n"
        "languages: [python]\n"
        "extra_sandbox_packages:\n  - pip:pytest\n"
    )
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "wip: add extra_sandbox_packages")

    _no_triage(monkeypatch)

    result = ImplementStage._run_scope_guardrail(
        ctx,
        t,
        repo,
        branch,
        summary="agent summary",
        ref_files=None,
        file_map={".robotsix-mill/config.yaml"},
        settings=ctx.settings,
        spec="add extra_sandbox_packages",
        current_feedback=None,
    )

    # Guard did not interfere; the only changed file is in scope.
    assert result.action == "skip_iteration"
    assert result.outcome is None


def test_repo_settings_guard_blocks_dropped_keys(ctx_factory, tmp_path, monkeypatch):
    """(b) An edit that replaces the file with only extra_sandbox_packages,
    dropping test_command/smoke_command → guard blocks with feedback
    naming the dropped keys."""
    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(forge_remote_url=remote, test_command="true")
    t = _ticket(ctx)
    _write_file_map(ctx, t, ".robotsix-mill/config.yaml")

    repo, branch = _seed_repo_settings(
        ctx,
        remote,
        t,
        "test_command: pytest -q\nsmoke_command: scripts/smoke.sh\n",
    )
    # Clobber the file — only the ticket-specific key remains.
    (repo / ".robotsix-mill" / "config.yaml").write_text(
        "extra_sandbox_packages:\n  - pip:pytest\n"
    )
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "wip: clobber config")

    _no_triage(monkeypatch)

    result = ImplementStage._run_scope_guardrail(
        ctx,
        t,
        repo,
        branch,
        summary="agent summary",
        ref_files=None,
        file_map={".robotsix-mill/config.yaml"},
        settings=ctx.settings,
        spec="add extra_sandbox_packages",
        current_feedback=None,
    )

    assert result.action == "return"
    assert result.outcome is not None
    assert result.outcome.next_state is State.BLOCKED
    note = result.outcome.note
    assert ".robotsix-mill/config.yaml" in note
    assert "test_command" in note
    assert "smoke_command" in note
    assert "do not rewrite the whole file" in note

    # A step event mirrors the block on the ticket timeline.
    events = [ev.note for ev in ctx.service.history(t.id) if ev.note]
    assert any("test_command" in n and "config.yaml" in n for n in events)


def test_repo_settings_guard_blocks_invalid_content(ctx_factory, tmp_path, monkeypatch):
    """(c) An edit introducing a wrong-typed key → guard blocks with the
    validator's problem in the feedback."""
    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(forge_remote_url=remote, test_command="true")
    t = _ticket(ctx)
    _write_file_map(ctx, t, ".robotsix-mill/config.yaml")

    repo, branch = _seed_repo_settings(ctx, remote, t, "test_command: pytest -q\n")
    # Introduce a wrong-typed key (test_command must be a string).
    (repo / ".robotsix-mill" / "config.yaml").write_text("test_command: 5\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "wip: wrong-typed key")

    _no_triage(monkeypatch)

    result = ImplementStage._run_scope_guardrail(
        ctx,
        t,
        repo,
        branch,
        summary="agent summary",
        ref_files=None,
        file_map={".robotsix-mill/config.yaml"},
        settings=ctx.settings,
        spec="edit config",
        current_feedback=None,
    )

    assert result.action == "return"
    assert result.outcome is not None
    assert result.outcome.next_state is State.BLOCKED
    assert "test_command" in result.outcome.note
    assert "config.yaml" in result.outcome.note


def test_repo_settings_guard_ignores_untouched_config(
    ctx_factory, tmp_path, monkeypatch
):
    """A ticket that does not touch .robotsix-mill/config.yaml is not
    affected by the guard (it returns None immediately)."""
    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(forge_remote_url=remote, test_command="true")
    t = _ticket(ctx)
    _write_file_map(ctx, t, "a.txt")

    repo = ctx.service.workspace(t).dir / "repo"
    _clone_repo_to(ctx, remote, repo)
    (repo / "a.txt").write_text("in scope")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "wip: in scope only")

    _no_triage(monkeypatch)

    result = ImplementStage._run_scope_guardrail(
        ctx,
        t,
        repo,
        f"mill/{t.id}",
        summary="agent summary",
        ref_files=None,
        file_map={"a.txt"},
        settings=ctx.settings,
        spec="add a.txt",
        current_feedback=None,
    )

    # No config.yaml in the diff → guard is a no-op; in-scope change passes.
    assert result.action == "skip_iteration"
    assert result.outcome is None


# --- binary artifact auto-cleanup in scope guardrail ----------------------


def test_binary_artifact_auto_cleanup_skips_triage(ctx_factory, tmp_path, monkeypatch):
    """When all out-of-scope files are binary artifacts, the scope-triage
    LLM is NOT invoked, the binary files are auto-cleaned, and the result
    is skip_iteration (ticket continues to test gate)."""
    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(
        forge_remote_url=remote,
        test_command="true",
    )
    t = _ticket(ctx)
    _write_file_map(ctx, t, "a.txt")

    repo = ctx.service.workspace(t).dir / "repo"
    _clone_repo_to(ctx, remote, repo)

    # Create a binary artifact file (test.db) that is out-of-scope.
    db_path = repo / "test.db"
    db_path.write_bytes(b"\x00\x01\x02\x03SQLite format 3\0")
    _git(repo, "add", "test.db")
    _git(repo, "commit", "-q", "-m", "wip with binary")

    settings = ctx.settings

    # Mock scope-triage to verify it is NOT called.
    import robotsix_mill.agents.scope_triage as scope_triage_mod

    triage_called = []

    def _fake_triage(
        *, settings, ticket_spec, file_map, out_of_scope_files, diff_summaries
    ):
        triage_called.append(1)
        raise AssertionError("scope-triage should not be called for binary artifacts")

    monkeypatch.setattr(scope_triage_mod, "run_scope_triage_agent", _fake_triage)

    result = ImplementStage._run_scope_guardrail(
        ctx,
        t,
        repo,
        f"mill/{t.id}",
        summary="agent summary",
        ref_files=None,
        file_map={"a.txt"},
        settings=settings,
        spec="add a.txt",
        current_feedback=None,
    )

    # a) scope-triage LLM NOT invoked
    assert len(triage_called) == 0, (
        "scope-triage agent should not be called for binary-only out-of-scope"
    )

    # b) binary file no longer exists on disk
    assert not db_path.exists(), "binary artifact should be removed from disk"

    # c) result is skip_iteration
    assert result.action == "skip_iteration"
    assert result.outcome is None

    # d) step event contains auto-REJECT with filename
    history = ctx.service.history(t.id)
    events = [ev.note for ev in history if ev.note]
    assert any(
        "scope-triage auto-REJECT (binary artifacts)" in note and "`test.db`" in note
        for note in events
    ), f"auto-REJECT step event missing; history events: {events}"


def test_binary_artifact_cleanup_with_text_files_still_calls_triage(
    ctx_factory, tmp_path, monkeypatch
):
    """When out-of-scope files include both a binary artifact AND a text
    file, the binary is auto-cleaned AND the text file is still passed to
    the scope-triage LLM (called exactly once, with only the text file)."""
    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(
        forge_remote_url=remote,
        test_command="true",
    )
    t = _ticket(ctx)
    _write_file_map(ctx, t, "a.txt")

    repo = ctx.service.workspace(t).dir / "repo"
    _clone_repo_to(ctx, remote, repo)

    # Create a binary artifact AND a text file, both out-of-scope.
    db_path = repo / "test.db"
    db_path.write_bytes(b"\x00\x01\x02\x03SQLite format 3\0")
    (repo / "README.md").write_text("out of scope text edit")
    _git(repo, "add", "test.db", "README.md")
    _git(repo, "commit", "-q", "-m", "wip with binary and text")

    settings = ctx.settings

    # Mock scope-triage to capture what files it receives.
    import robotsix_mill.agents.scope_triage as scope_triage_mod
    from robotsix_mill.agents.scope_triage import ScopeTriageVerdict

    triage_calls = []

    def _fake_triage(
        *, settings, ticket_spec, file_map, out_of_scope_files, diff_summaries
    ):
        triage_calls.append((out_of_scope_files, diff_summaries))
        return ScopeTriageVerdict(
            action="EXPAND",
            justification="README.md is a natural side-effect edit",
            expand_files=["README.md"],
        )

    monkeypatch.setattr(scope_triage_mod, "run_scope_triage_agent", _fake_triage)

    result = ImplementStage._run_scope_guardrail(
        ctx,
        t,
        repo,
        f"mill/{t.id}",
        summary="agent summary",
        ref_files=None,
        file_map={"a.txt"},
        settings=settings,
        spec="add a.txt",
        current_feedback=None,
    )

    # Binary file is removed from disk.
    assert not db_path.exists(), "binary artifact should be removed from disk"

    # Triage agent is called exactly once.
    assert len(triage_calls) == 1, (
        "scope-triage should be called exactly once for mixed out-of-scope"
    )

    out_of_scope_files, diff_summaries = triage_calls[0]

    # Only the text file is passed to triage.
    assert out_of_scope_files == ["README.md"], (
        f"expected only README.md, got {out_of_scope_files}"
    )
    assert "README.md" in diff_summaries
    assert "test.db" not in diff_summaries

    # Auto-REJECT step event was emitted for the binary.
    history = ctx.service.history(t.id)
    events = [ev.note for ev in history if ev.note]
    assert any(
        "scope-triage auto-REJECT (binary artifacts)" in note and "`test.db`" in note
        for note in events
    )

    # Result should be EXPAND (continue or skip_iteration depending on
    # whether expand files need re-run). Since README.md may or may not
    # already be in changed, either is fine — but it should not be a
    # return (which would mean BLOCKED).
    assert result.action in ("continue", "skip_iteration")


def test_binary_artifact_git_numstat_fallback(ctx_factory, tmp_path, monkeypatch):
    """A file without a known binary extension but detected by git numstat
    as binary is still auto-cleaned."""
    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(
        forge_remote_url=remote,
        test_command="true",
    )
    t = _ticket(ctx)
    _write_file_map(ctx, t, "a.txt")

    repo = ctx.service.workspace(t).dir / "repo"
    _clone_repo_to(ctx, remote, repo)

    # Create a file with a non-binary extension but binary content
    # (git will treat it as binary).
    weird_path = repo / "datafile.dat"
    weird_path.write_bytes(b"\x00\x01\x02\x03\x04\x05\x06\x07\x08")
    _git(repo, "add", "datafile.dat")
    _git(repo, "commit", "-q", "-m", "wip with misnamed binary")

    settings = ctx.settings

    import robotsix_mill.agents.scope_triage as scope_triage_mod

    triage_called = []

    def _fake_triage(
        *, settings, ticket_spec, file_map, out_of_scope_files, diff_summaries
    ):
        triage_called.append(1)
        raise AssertionError("scope-triage should not be called")

    monkeypatch.setattr(scope_triage_mod, "run_scope_triage_agent", _fake_triage)

    result = ImplementStage._run_scope_guardrail(
        ctx,
        t,
        repo,
        f"mill/{t.id}",
        summary="agent summary",
        ref_files=None,
        file_map={"a.txt"},
        settings=settings,
        spec="add a.txt",
        current_feedback=None,
    )

    assert len(triage_called) == 0
    assert not weird_path.exists(), "misnamed binary should be removed from disk"
    assert result.action == "skip_iteration"


def test_binary_artifact_untracked_file_cleanup(ctx_factory, tmp_path, monkeypatch):
    """An untracked binary file (created by agent runtime, never committed)
    is still detected and cleaned by os.unlink after git checkout is a no-op."""
    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(
        forge_remote_url=remote,
        test_command="true",
    )
    t = _ticket(ctx)
    _write_file_map(ctx, t, "a.txt")

    repo = ctx.service.workspace(t).dir / "repo"
    _clone_repo_to(ctx, remote, repo)

    # Create an untracked binary file — NOT committed.
    untracked_db = repo / "mail.db"
    untracked_db.write_bytes(b"\x00\x01\x02\x03SQLite format 3\0")

    # Also modify a tracked, in-scope file so that changed_files returns
    # something we can work with alongside the untracked binary.
    (repo / "a.txt").write_text("modified in-scope file")
    _git(repo, "add", "a.txt")
    _git(repo, "commit", "-q", "-m", "in-scope change")

    settings = ctx.settings

    import robotsix_mill.agents.scope_triage as scope_triage_mod

    triage_called = []

    def _fake_triage(
        *, settings, ticket_spec, file_map, out_of_scope_files, diff_summaries
    ):
        triage_called.append(1)
        raise AssertionError("scope-triage should not be called")

    monkeypatch.setattr(scope_triage_mod, "run_scope_triage_agent", _fake_triage)

    result = ImplementStage._run_scope_guardrail(
        ctx,
        t,
        repo,
        f"mill/{t.id}",
        summary="agent summary",
        ref_files=None,
        file_map={"a.txt"},
        settings=settings,
        spec="add a.txt",
        current_feedback=None,
    )

    assert len(triage_called) == 0
    assert not untracked_db.exists(), (
        "untracked binary artifact should be removed from disk"
    )
    assert result.action == "skip_iteration"


# --- scope-triage flood guard ---------------------------------------------


def test_scope_triage_flood_guard_blocks(ctx_factory, tmp_path, monkeypatch):
    """When the out-of-scope TEXT file count exceeds
    scope_triage_max_files, the flood guard short-circuits: the
    scope-triage LLM is NEVER called, the result is BLOCKED, and a
    flood-guard step event with a truncated sample is recorded."""
    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(
        forge_remote_url=remote,
        test_command="true",
        scope_triage_max_files=5,
    )
    t = _ticket(ctx)
    _write_file_map(ctx, t, "a.txt")

    repo = ctx.service.workspace(t).dir / "repo"
    _clone_repo_to(ctx, remote, repo)

    # Create more out-of-scope text files than the cap (5) and well
    # past _FLOOD_SAMPLE_SIZE-independent truncation logic.
    n_files = 12
    for i in range(n_files):
        (repo / f"flood_{i:02d}.txt").write_text(f"flood file {i}\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "wip: artifact flood")

    settings = ctx.settings

    import robotsix_mill.agents.scope_triage as scope_triage_mod

    triage_called = []

    def _fake_triage(
        *, settings, ticket_spec, file_map, out_of_scope_files, diff_summaries
    ):
        triage_called.append(1)
        raise AssertionError("scope-triage should not be called for a flood")

    monkeypatch.setattr(scope_triage_mod, "run_scope_triage_agent", _fake_triage)

    result = ImplementStage._run_scope_guardrail(
        ctx,
        t,
        repo,
        f"mill/{t.id}",
        summary="agent summary",
        ref_files=None,
        file_map={"a.txt"},
        settings=settings,
        spec="add a.txt",
        current_feedback=None,
    )

    assert len(triage_called) == 0, "LLM must not be called for a flood"
    assert result.action == "return"
    assert result.outcome is not None
    assert result.outcome.next_state is State.BLOCKED
    assert "flood guard" in result.outcome.note
    # 12 files > _FLOOD_SAMPLE_SIZE? No (20). But the message still
    # reports the count and cap.
    assert "12" in result.outcome.note
    assert "5" in result.outcome.note

    # A flood-guard step event was recorded.
    events = [ev.note for ev in ctx.service.history(t.id) if ev.note]
    assert any("scope-triage flood guard" in note for note in events)


def test_scope_triage_flood_guard_truncates_sample(ctx_factory, tmp_path, monkeypatch):
    """When the out-of-scope count exceeds _FLOOD_SAMPLE_SIZE, the
    operator-facing message truncates the sample with a '+N more' marker."""
    from robotsix_mill.stages.implement import _FLOOD_SAMPLE_SIZE

    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(
        forge_remote_url=remote,
        test_command="true",
        scope_triage_max_files=5,
    )
    t = _ticket(ctx)
    _write_file_map(ctx, t, "a.txt")

    repo = ctx.service.workspace(t).dir / "repo"
    _clone_repo_to(ctx, remote, repo)

    n_files = _FLOOD_SAMPLE_SIZE + 5
    for i in range(n_files):
        (repo / f"flood_{i:03d}.txt").write_text(f"flood file {i}\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "wip: big artifact flood")

    settings = ctx.settings

    import robotsix_mill.agents.scope_triage as scope_triage_mod

    monkeypatch.setattr(
        scope_triage_mod,
        "run_scope_triage_agent",
        lambda **_k: (_ for _ in ()).throw(AssertionError("must not be called")),
    )

    result = ImplementStage._run_scope_guardrail(
        ctx,
        t,
        repo,
        f"mill/{t.id}",
        summary="agent summary",
        ref_files=None,
        file_map={"a.txt"},
        settings=settings,
        spec="add a.txt",
        current_feedback=None,
    )

    assert result.outcome is not None
    assert result.outcome.next_state is State.BLOCKED
    assert "flood guard" in result.outcome.note
    assert "more)" in result.outcome.note
    assert "+5 more" in result.outcome.note


def test_scope_triage_flood_guard_below_cap_calls_llm(
    ctx_factory, tmp_path, monkeypatch
):
    """Out-of-scope count <= cap: the flood guard does NOT trip — but the
    deterministic stray-file gate now owns ADDED out-of-scope files, so
    the two brand-new files block for human review BEFORE any scope-triage
    LLM call (the gate is what a below-cap set of new files hits)."""
    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(
        forge_remote_url=remote,
        test_command="true",
        scope_triage_max_files=5,
    )
    t = _ticket(ctx)
    _write_file_map(ctx, t, "a.txt")

    repo = ctx.service.workspace(t).dir / "repo"
    _clone_repo_to(ctx, remote, repo)

    # Only 2 out-of-scope text files — well under the cap of 5.
    for i in range(2):
        (repo / f"small_{i}.txt").write_text(f"small file {i}\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "wip: small out-of-scope set")

    settings = ctx.settings

    import robotsix_mill.agents.scope_triage as scope_triage_mod

    triage_called = []

    def _fake_triage(
        *, settings, ticket_spec, file_map, out_of_scope_files, diff_summaries
    ):
        triage_called.append(out_of_scope_files)
        raise AssertionError("scope-triage must not see added strays")

    monkeypatch.setattr(scope_triage_mod, "run_scope_triage_agent", _fake_triage)

    result = ImplementStage._run_scope_guardrail(
        ctx,
        t,
        repo,
        f"mill/{t.id}",
        summary="agent summary",
        ref_files=None,
        file_map={"a.txt"},
        settings=settings,
        spec="add a.txt",
        current_feedback=None,
    )

    assert triage_called == [], "added strays must be caught by the gate, not the LLM"
    assert result.action == "return"
    assert result.outcome is not None
    assert result.outcome.next_state is State.BLOCKED
    assert "stray-file gate" in result.outcome.note
    assert "flood guard" not in (result.outcome.note or "")


# --- modules.yaml auto-EXPAND in scope guardrail --------------------------


def test_modules_yaml_repath_in_scope_auto_expands(ctx_factory, tmp_path, monkeypatch):
    """AC1: a refactor that re-paths in-scope modules in docs/modules.yaml
    is auto-EXPANDed — no LLM invoked, file_map gains the file."""
    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(
        forge_remote_url=remote,
        test_command="true",
    )
    t = _ticket(ctx)

    repo = ctx.service.workspace(t).dir / "repo"
    _clone_repo_to(ctx, remote, repo)

    # Seed the base with old.py TRACKED and docs/modules.yaml pointing to it.
    (repo / "src" / "robotsix_mill").mkdir(parents=True, exist_ok=True)
    (repo / "src" / "robotsix_mill" / "old.py").write_text("# old module")
    (repo / "docs").mkdir(exist_ok=True)
    (repo / "docs" / "modules.yaml").write_text(
        "modules:\n  - id: my_module\n    paths:\n      - src/robotsix_mill/old.py\n"
    )
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "seed old module")
    _git(repo, "push", "origin", "main")

    # Create the mill branch and move the module with git mv.
    branch = f"mill/{t.id}"
    _git(repo, "checkout", "-q", "-b", branch)
    pkg = repo / "src" / "robotsix_mill" / "pkg"
    pkg.mkdir(parents=True)
    _git(repo, "mv", "src/robotsix_mill/old.py", "src/robotsix_mill/pkg/new.py")

    # Re-path docs/modules.yaml to the new location.
    (repo / "docs" / "modules.yaml").write_text(
        "modules:\n"
        "  - id: my_module\n"
        "    paths:\n"
        "      - src/robotsix_mill/pkg/new.py\n"
    )
    _git(repo, "add", "docs/modules.yaml")
    _git(repo, "commit", "-q", "-m", "wip: move module")

    # file_map contains only the new path (the moved file).
    _write_file_map(ctx, t, "src/robotsix_mill/pkg/new.py")

    # Mock scope-triage to prove it is NOT called for this file.
    import robotsix_mill.agents.scope_triage as scope_triage_mod

    def _fake_triage(
        *, settings, ticket_spec, file_map, out_of_scope_files, diff_summaries
    ):
        raise AssertionError(
            "LLM must NOT be called — docs/modules.yaml should be "
            "auto-EXPANDed deterministically"
        )

    monkeypatch.setattr(scope_triage_mod, "run_scope_triage_agent", _fake_triage)

    result = ImplementStage._run_scope_guardrail(
        ctx,
        t,
        repo,
        branch,
        summary="agent summary",
        ref_files=None,
        file_map={"src/robotsix_mill/pkg/new.py"},
        settings=ctx.settings,
        spec="move old.py to pkg/new.py",
        current_feedback=None,
    )

    # AC1: auto-EXPAND → skip_iteration
    assert result.action == "skip_iteration"
    assert result.file_map is not None
    assert "docs/modules.yaml" in result.file_map

    # Step event recording the auto-EXPAND was emitted.
    history = ctx.service.history(t.id)
    events = [ev.note for ev in history if ev.note]
    assert any(
        "scope-triage auto-EXPAND" in note
        and "docs/modules.yaml" in note
        and "registry sync" in note
        for note in events
    ), f"auto-EXPAND step event missing; history events: {events}"


def test_modules_yaml_new_unrelated_module_still_flagged(
    ctx_factory, tmp_path, monkeypatch
):
    """AC2: registering a NEW module in docs/modules.yaml with paths NOT in
    file_map is NOT auto-EXPANDed — it stays in out_of_scope and reaches
    the LLM (or blocks when triage is disabled)."""
    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(
        forge_remote_url=remote,
        test_command="true",
    )
    t = _ticket(ctx)

    repo = ctx.service.workspace(t).dir / "repo"
    _clone_repo_to(ctx, remote, repo)

    # Seed docs/modules.yaml with a paths: entry.
    (repo / "docs").mkdir(exist_ok=True)
    (repo / "docs" / "modules.yaml").write_text(
        "modules:\n  - id: my_module\n    paths:\n      - src/robotsix_mill/legit.py\n"
    )
    _git(repo, "add", "docs/modules.yaml")
    _git(repo, "commit", "-q", "-m", "seed modules.yaml")
    _git(repo, "push", "origin", "main")

    # Create mill branch with a legitimate in-scope change AND an
    # unrelated modules.yaml addition.
    branch = f"mill/{t.id}"
    _git(repo, "checkout", "-q", "-b", branch)

    # In-scope change: the legit file.
    (repo / "src" / "robotsix_mill").mkdir(parents=True, exist_ok=True)
    (repo / "src" / "robotsix_mill" / "legit.py").write_text("# legit change")
    _git(repo, "add", "src/robotsix_mill/legit.py")

    # Unrelated: register a brand-new module entry in modules.yaml.
    (repo / "docs" / "modules.yaml").write_text(
        "modules:\n"
        "  - id: my_module\n"
        "    paths:\n"
        "      - src/robotsix_mill/legit.py\n"
        "  - id: unrelated_module\n"
        "    paths:\n"
        "      - src/robotsix_mill/unrelated.py\n"
    )
    _git(repo, "add", "docs/modules.yaml")
    _git(repo, "commit", "-q", "-m", "wip: legit + unrelated registry")

    # file_map contains only the legitimate file.
    _write_file_map(ctx, t, "src/robotsix_mill/legit.py")

    # Mock scope-triage to capture what out_of_scope_files it receives.
    import robotsix_mill.agents.scope_triage as scope_triage_mod
    from robotsix_mill.agents.scope_triage import ScopeTriageVerdict

    triage_calls = []

    def _fake_triage(
        *, settings, ticket_spec, file_map, out_of_scope_files, diff_summaries
    ):
        triage_calls.append((out_of_scope_files, diff_summaries))
        return ScopeTriageVerdict(
            action="REJECT",
            justification="Unrelated module registered",
            expand_files=[],
        )

    monkeypatch.setattr(scope_triage_mod, "run_scope_triage_agent", _fake_triage)

    result = ImplementStage._run_scope_guardrail(
        ctx,
        t,
        repo,
        branch,
        summary="agent summary",
        ref_files=None,
        file_map={"src/robotsix_mill/legit.py"},
        settings=ctx.settings,
        spec="update legit.py",
        current_feedback=None,
    )

    # The triage agent WAS called (docs/modules.yaml was NOT auto-EXPANDed).
    assert len(triage_calls) == 1, (
        "scope-triage should be called because unrelated module path is not in file_map"
    )
    out_of_scope_files, _ = triage_calls[0]
    assert "docs/modules.yaml" in out_of_scope_files, (
        "docs/modules.yaml should remain in out_of_scope_files"
    )
    # The guardrail returns because the LLM issued REJECT.
    assert result.action == "return"


def test_modules_yaml_added_paths_parses_diff(tmp_path):
    """Unit test: _modules_yaml_added_paths correctly extracts added path
    tokens from a git diff, ignoring removed lines, comments, and non-path
    YAML keys."""
    from robotsix_mill.stages.implement import _modules_yaml_added_paths

    # Build a minimal git repo with a base and a branch that modifies
    # docs/modules.yaml.
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "t@t")
    _git(repo, "config", "user.name", "t")

    # Base commit: empty modules.yaml.
    (repo / "docs").mkdir(exist_ok=True)
    (repo / "docs" / "modules.yaml").write_text(
        "modules:\n"
        "  - id: existing\n"
        "    description: already present\n"
        "    paths:\n"
        "      - src/robotsix_mill/existing.py\n"
    )
    _git(repo, "add", "docs/modules.yaml")
    _git(repo, "commit", "-q", "-m", "base")
    # Create a fake remote ref so origin/main resolves.
    _git(repo, "branch", "-M", "main")

    # Modify: add new paths, a comment line, a description line, and
    # delete an old path. The helper must:
    # - pick up the added paths (renamed.py, brand_new.py)
    # - ignore the removed path (existing.py)
    # - ignore comment/description/id lines.
    (repo / "docs" / "modules.yaml").write_text(
        "modules:\n"
        "  - id: existing\n"
        "    description: already present (updated description)\n"
        "    paths:\n"
        "      - src/robotsix_mill/renamed.py\n"
        "      - src/robotsix_mill/brand_new.py\n"
        "  # comment line\n"
    )
    _git(repo, "add", "docs/modules.yaml")

    # We need origin/main to be the base commit. Since we can't easily
    # make a real remote, we use a trick: tag the base commit as a
    # substitute for origin/main in the git diff call. Actually, the
    # helper uses `origin/{target_branch}`, so we need a real remote.
    # Create a bare clone as the "remote":
    bare = tmp_path / "remote.git"
    subprocess.run(
        ["git", "clone", "--bare", "-q", str(repo), str(bare)],
        check=True,
        capture_output=True,
    )
    _git(repo, "remote", "add", "origin", f"file://{bare}")
    # Fetch so origin/main is known locally.
    _git(repo, "fetch", "-q", "origin")

    # Now the helper should diff HEAD (uncommitted) against origin/main.
    added = _modules_yaml_added_paths(repo, "main")

    assert "src/robotsix_mill/renamed.py" in added, (
        f"expected renamed.py in added paths, got {added}"
    )
    assert "src/robotsix_mill/brand_new.py" in added, (
        f"expected brand_new.py in added paths, got {added}"
    )
    # Removed path must NOT appear.
    assert "src/robotsix_mill/existing.py" not in added, (
        "removed path existing.py should not be in added paths"
    )
    # Non-path lines must NOT appear.
    for non_path in (
        "description:",
        "id:",
        "modules:",
        "# comment line",
    ):
        assert non_path not in added, (
            f"non-path token {non_path!r} should not be in added paths"
        )
    # Comment and description variants.
    assert "already present (updated description)" not in added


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


# --- prerequisite gate --------------------------------------------------


def _no_prereq_block_spec():
    return "## Problem\nDo a thing.\n## Acceptance criteria\n- works\n"


def test_prereq_gate_disabled_never_checks(ctx_factory, tmp_path, monkeypatch):
    """Gate explicitly disabled: run_prerequisite_check is never called and
    behaviour is unchanged — the stage proceeds to the agent."""
    from robotsix_mill.agents import prerequisite

    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(
        forge_remote_url=remote,
        test_command="true",
        review_enabled="false",
        prerequisite_gate_enabled="false",
    )
    assert ctx.settings.prerequisite_gate_enabled is False

    called = {"n": 0}

    def _spy(*a, **kw):
        called["n"] += 1
        return {"unmet": [], "reason": "x"}

    monkeypatch.setattr(prerequisite, "run_prerequisite_check", _spy)
    monkeypatch.setattr(
        coding, "run_implement_agent", _fake_agent({"feature.txt": "x"})
    )
    t = _ticket(ctx)
    _write_file_map(ctx, t, "feature.txt")

    out = ImplementStage().run(t, ctx)
    assert out.next_state is State.DOCUMENTING
    assert called["n"] == 0


def test_prereq_gate_unmet_blocks_without_agent(ctx_factory, tmp_path, monkeypatch):
    """Gate enabled + an unmet prerequisite → BLOCKED, naming the
    directive, WITHOUT invoking run_implement_agent."""
    from robotsix_mill.agents import prerequisite

    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(
        forge_remote_url=remote,
        test_command="true",
        review_enabled="false",
        prerequisite_gate_enabled="true",
    )

    monkeypatch.setattr(
        prerequisite,
        "run_prerequisite_check",
        lambda *a, **kw: {
            "unmet": ["symbol CostLogSource from robotsix_llmio"],
            "reason": "unmet",
        },
    )

    def _boom(*a, **kw):
        raise AssertionError("run_implement_agent must NOT be called")

    monkeypatch.setattr(coding, "run_implement_agent", _boom)
    t = _ticket(ctx)
    _write_file_map(ctx, t, "feature.txt")

    out = ImplementStage().run(t, ctx)
    assert out.next_state is State.BLOCKED
    assert "CostLogSource" in out.note
    assert "prerequisite" in out.note.lower()


def test_prereq_gate_default_activation_blocks_without_agent(
    ctx_factory, tmp_path, monkeypatch
):
    """Flag left at its NEW default (not set explicitly) + an unmet
    prerequisite → BLOCKED, WITHOUT invoking run_implement_agent. Proves
    the default activation works end-to-end."""
    from robotsix_mill.agents import prerequisite

    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(
        forge_remote_url=remote,
        test_command="true",
        review_enabled="false",
    )
    # The flag is on by default now — the test must NOT set it.
    assert ctx.settings.prerequisite_gate_enabled is True

    monkeypatch.setattr(
        prerequisite,
        "run_prerequisite_check",
        lambda *a, **kw: {
            "unmet": ["symbol CostLogSource from robotsix_llmio"],
            "reason": "unmet",
        },
    )

    def _boom(*a, **kw):
        raise AssertionError("run_implement_agent must NOT be called")

    monkeypatch.setattr(coding, "run_implement_agent", _boom)
    t = _ticket(ctx)
    _write_file_map(ctx, t, "feature.txt")

    out = ImplementStage().run(t, ctx)
    assert out.next_state is State.BLOCKED
    assert "CostLogSource" in out.note
    assert "prerequisite" in out.note.lower()


def test_prereq_gate_met_proceeds(ctx_factory, tmp_path, monkeypatch):
    """Gate enabled + all prerequisites met → stage proceeds to the
    agent exactly as before."""
    from robotsix_mill.agents import prerequisite

    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(
        forge_remote_url=remote,
        test_command="true",
        review_enabled="false",
        prerequisite_gate_enabled="true",
    )
    monkeypatch.setattr(
        prerequisite,
        "run_prerequisite_check",
        lambda *a, **kw: {"unmet": [], "reason": "ok"},
    )
    monkeypatch.setattr(
        coding, "run_implement_agent", _fake_agent({"feature.txt": "x"})
    )
    t = _ticket(ctx)
    _write_file_map(ctx, t, "feature.txt")

    out = ImplementStage().run(t, ctx)
    assert out.next_state is State.DOCUMENTING


def test_prereq_gate_best_effort_on_error(ctx_factory, tmp_path, monkeypatch):
    """Gate enabled but run_prerequisite_check raises → stage logs a
    warning and proceeds (best-effort), rather than blocking."""
    from robotsix_mill.agents import prerequisite

    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(
        forge_remote_url=remote,
        test_command="true",
        review_enabled="false",
        prerequisite_gate_enabled="true",
    )

    def _boom(*a, **kw):
        raise RuntimeError("checker exploded")

    monkeypatch.setattr(prerequisite, "run_prerequisite_check", _boom)
    monkeypatch.setattr(
        coding, "run_implement_agent", _fake_agent({"feature.txt": "x"})
    )
    t = _ticket(ctx)
    _write_file_map(ctx, t, "feature.txt")

    out = ImplementStage().run(t, ctx)
    assert out.next_state is State.DOCUMENTING


# ---------------------------------------------------------------------------
# prepare hook integration tests
# ---------------------------------------------------------------------------


def test_prepare_hook_failure_blocks_before_prerequisite_gate(
    ctx_factory,
    tmp_path,
    monkeypatch,
):
    """When ``run_prepare_hook`` returns an error, implement short-circuits
    to BLOCKED with that error BEFORE the prerequisite gate runs."""
    from robotsix_mill.agents import prerequisite

    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(
        forge_remote_url=remote,
        test_command="true",
        review_enabled="false",
        prerequisite_gate_enabled="true",
    )

    prereq_called = []

    def _spy_prereq(*args, **kwargs):
        prereq_called.append(1)

    monkeypatch.setattr(
        prerequisite,
        "run_prerequisite_check",
        _spy_prereq,
    )
    monkeypatch.setattr(
        ImplementStage,
        "_run_prerequisite_gate",
        _spy_prereq,
    )

    from robotsix_mill.stages import hooks as hooks_mod

    monkeypatch.setattr(
        hooks_mod,
        "run_prepare_hook",
        lambda repo_dir, ticket_id, workspace_dir: (
            "prepare hook exited 2: setup failed"
        ),
    )

    t = _ticket(ctx)
    _write_file_map(ctx, t, "dummy.txt")

    out = ImplementStage().run(t, ctx)

    assert out.next_state is State.BLOCKED
    assert "prepare hook exited 2" in out.note
    assert "setup failed" in out.note
    # Prerequisite gate must NOT have been called — the hook blocked first.
    assert len(prereq_called) == 0


# ── gitignored-edit detection (manifest boards: writes git can't see) ──


def test_claimed_gitignored_edits_detects_invisible_writes(tmp_path):
    """Edit tool-calls that landed in a gitignored sub-tree (the
    robotsix-mill-ros2 ``/src/*`` manifest layout) are named, so the
    'no changes produced' block tells the operator WHAT happened."""
    import json as _json

    remote = make_bare_repo(tmp_path)
    repo_dir = tmp_path / "clone"
    git_ops.clone(remote, repo_dir, "main")
    (repo_dir / ".gitignore").write_text("/src/*\n")
    git_ops.commit_all(repo_dir, "ignore vendored sources")
    target = repo_dir / "src" / "pkg" / "msg"
    target.mkdir(parents=True)
    (target / "Status.msg").write_text("int32 code\n")
    (repo_dir / "tracked.txt").write_text("visible\n")

    msgs = _json.dumps(
        [
            {
                "parts": [
                    {
                        "part_kind": "tool-call",
                        "tool_name": "write_file",
                        "args": {"path": "src/pkg/msg/Status.msg"},
                        "tool_call_id": "c1",
                    },
                    {
                        "part_kind": "tool-call",
                        "tool_name": "write_file",
                        "args": {"path": "tracked.txt"},
                        "tool_call_id": "c2",
                    },
                    {
                        "part_kind": "tool-call",
                        "tool_name": "Write",
                        # absolute path INSIDE the clone (Claude SDK style)
                        "args": {"file_path": str(target / "Status.msg")},
                        "tool_call_id": "c3",
                    },
                    {
                        "part_kind": "tool-call",
                        "tool_name": "Write",
                        # absolute path OUTSIDE the clone → skipped
                        "args": {"file_path": "/etc/hosts"},
                        "tool_call_id": "c4",
                    },
                ]
            }
        ]
    ).encode()

    hits = ImplementStage._claimed_gitignored_edits(repo_dir, msgs)
    assert hits == ["src/pkg/msg/Status.msg"]


def test_claimed_gitignored_edits_fail_open(tmp_path):
    """Malformed input never raises — the detector only enriches notes."""
    assert ImplementStage._claimed_gitignored_edits(tmp_path, b"{bad") == []
    assert ImplementStage._claimed_gitignored_edits(tmp_path, None) == []


def test_scope_triage_new_file_summary_shows_content(
    ctx_factory, tmp_path, monkeypatch
):
    """A brand-new file the ticket scope never cited is a stray: the
    deterministic stray-file gate BLOCKS it for human review BEFORE any
    scope-triage LLM sees it — the old "show the new file's head to the
    triage agent" path is unreachable for ADDED files (this is the leak
    vector the gate closes: an accidentally-written state file would have
    sailed through triage)."""
    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(
        forge_remote_url=remote,
        test_command="true",
        review_enabled="false",
        max_fix_iterations="3",
    )
    t = _ticket(ctx)

    ws = ctx.service.workspace(t)
    (ws.artifacts_dir / "file_map.json").write_text(
        '[{"file": "wip.txt", "note": "only this file"}]',
        encoding="utf-8",
    )

    def _run(*, settings, repo_dir, spec, **_kwargs):
        del settings, spec
        (Path(repo_dir) / "wip.txt").write_text("in scope")
        # Brand-new file, never tracked → would show an empty diff to the
        # triage agent; the gate must intercept it first.
        (Path(repo_dir) / "brand_new_module.py").write_text(
            "def shiny_new_helper():\n    return 42\n"
        )
        return ("edit done", [], "", None, None, False, "")

    monkeypatch.setattr(coding, "run_implement_agent", _run)

    import robotsix_mill.agents.scope_triage as scope_triage_mod

    called = []

    def _fake_triage(*_args, **_kwargs):
        called.append(1)
        raise AssertionError("scope-triage must not be called for a stray")

    monkeypatch.setattr(scope_triage_mod, "run_scope_triage_agent", _fake_triage)

    outcome = ImplementStage().run(t, ctx)

    assert called == [], "stray-file gate must block before any scope-triage LLM call"
    assert outcome.next_state is State.BLOCKED
    assert "stray-file gate" in (outcome.note or "")
    assert "brand_new_module.py" in (outcome.note or "")


# ------------------------------------------------------------------


def test_convergence_backstop_halts_at_cycle_cap(ctx_factory, tmp_path, monkeypatch):
    """The preflight gate escalates to BLOCKED when
    ``implement_cycles`` reaches ``max_implement_review_cycles``.
    """
    remote = make_bare_repo(tmp_path)

    ctx = ctx_factory(
        forge_remote_url=remote,
        test_command="true",
        review_enabled="false",
        max_implement_review_cycles="2",
    )
    t = _ticket(ctx)
    _write_file_map(ctx, t, "feature.txt")

    # Seed the counter at the cap so preflight trips it.
    ctx.service.set_implement_cycles(t.id, 2)
    # Reload so ticket.implement_cycles reflects the set value.
    t = ctx.service.get(t.id)
    assert t.implement_cycles == 2

    out = ImplementStage().preflight(t, ctx)

    assert out is not None
    assert out.next_state is State.BLOCKED
    assert "cycle limit reached" in out.note.lower()
    assert "2/2" in out.note


def test_convergence_empty_diff_after_review_terminates_done(
    ctx_factory, tmp_path, monkeypatch
):
    """When a ticket returns from review (review_rounds > 0) and the
    branch has no commits beyond origin/main, there is genuinely nothing
    to merge — implement terminates DONE (already satisfied) instead of
    looping in BLOCKED (ticket 0976).
    """
    remote = make_bare_repo(tmp_path)

    ctx = ctx_factory(
        forge_remote_url=remote,
        test_command="true",
        review_enabled="true",
        max_implement_review_cycles="10",
    )
    t = _ticket(ctx)
    _write_file_map(ctx, t, "feature.txt")

    # Bypass gates that require a real sandbox / API key.
    monkeypatch.setattr(ImplementStage, "_run_prerequisite_gate", lambda *a, **kw: None)
    monkeypatch.setattr(ImplementStage, "_run_baseline_check", lambda *a, **kw: None)

    # Run implement once so the branch exists (creating the clone).
    # The agent produces a simple change that gets committed.
    def _run_once(*, repo_dir, **_kwargs):
        (Path(repo_dir) / "feature.txt").write_text("implemented")
        return ("done", ["feature.txt"], "", None, None, False, "")

    monkeypatch.setattr(coding, "run_implement_agent", _run_once)
    out1 = ImplementStage().run(t, ctx)
    # With review_enabled=True, the first pass should proceed to CODE_REVIEW.
    assert out1.next_state is State.CODE_REVIEW

    # Now simulate returning from review: set review_rounds > 0 and
    # RESET the branch so it has no commits beyond origin/main.
    t = ctx.service.get(t.id)
    ctx.service.set_review_rounds(t.id, 1)
    ws = ctx.service.workspace(t)
    repo_dir = ws.dir / "repo"
    branch = f"{ctx.settings.branch_prefix}{t.id}"
    target = "main"
    subprocess.run(
        ["git", "-C", str(repo_dir), "reset", "--hard", f"origin/{target}"],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "-C", str(repo_dir), "checkout", "-B", branch],
        check=True,
        capture_output=True,
    )

    t = ctx.service.get(t.id)
    assert t.review_rounds == 1

    # Second implement run: resuming=True, review_rounds>0, branch has no
    # commits ahead → genuine no-op → terminate DONE (already satisfied).
    out2 = ImplementStage().run(t, ctx)
    assert out2.next_state is State.DONE
    assert "already satisfied" in out2.note.lower()
    assert "empty diff" in out2.note.lower()


# --- operator resolution of a previous scope-triage ESCALATE --------------

_ZIZMOR = ".github/zizmor.yml"
_E710_ESCALATE = (
    "scope-triage ESCALATE: .github/zizmor.yml … the operator should confirm "
    f"this is the accepted path — out-of-scope: `{_ZIZMOR}`"
)


def _setup_escalated_ticket(ctx_factory, tmp_path, resume_note):
    """Replay e710: spec without the decision, ESCALATE on zizmor.yml,
    blocked → ready resume with *resume_note*, zizmor.yml still changed."""
    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(forge_remote_url=remote, test_command="true")
    t = _ticket(ctx)
    _write_file_map(ctx, t, "a.txt")
    ctx.service.transition(t.id, State.BLOCKED, note=_E710_ESCALATE)
    ctx.service.resume_blocked(t.id, note=resume_note)
    repo = ctx.service.workspace(t).dir / "repo"
    _clone_repo_to(ctx, remote, repo)
    # Seed the escalated file on origin/main so the branch MODIFIES it —
    # an added copy would be intercepted by the deterministic stray-file
    # gate before the operator-resolution logic ever ran.
    (repo / ".github").mkdir(exist_ok=True)
    (repo / _ZIZMOR).write_text("rules: {}\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "seed zizmor")
    _git(repo, "push", "origin", "main")
    (repo / _ZIZMOR).write_text("rules: { harden: true }\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "wip")
    return ctx, ctx.service.get(t.id), repo


def _run_guardrail(ctx, t, repo):
    return ImplementStage._run_scope_guardrail(
        ctx,
        t,
        repo,
        f"mill/{t.id}",
        summary="agent summary",
        ref_files=None,
        file_map={"a.txt"},
        settings=ctx.settings,
        spec="add a.txt",
        current_feedback=None,
    )


def _escalating_triage(monkeypatch, calls):
    import robotsix_mill.agents.scope_triage as scope_triage_mod
    from robotsix_mill.agents.scope_triage import ScopeTriageVerdict

    def _fake(**kwargs):
        calls.append(kwargs)
        return ScopeTriageVerdict(
            action="ESCALATE",
            justification=".github/zizmor.yml … the operator should confirm",
        )

    monkeypatch.setattr(scope_triage_mod, "run_scope_triage_agent", _fake)


def test_scope_triage_operator_resume_note_expands_escalated_file(
    ctx_factory, tmp_path, monkeypatch
):
    """Block on F, resume with a note naming F → EXPAND, not ESCALATE."""
    ctx, t, repo = _setup_escalated_ticket(
        ctx_factory,
        tmp_path,
        "Confirmed: .github/zizmor.yml is the accepted path, in scope.",
    )
    calls: list = []
    _escalating_triage(monkeypatch, calls)

    result = _run_guardrail(ctx, t, repo)

    assert calls == [], "operator-accepted file must not reach the LLM"
    assert result.action == "skip_iteration"
    assert result.file_map is not None and _ZIZMOR in result.file_map
    notes = [ev.note or "" for ev in ctx.service.history(t.id)]
    assert any(
        n.startswith(f"scope-triage: `{_ZIZMOR}` accepted by operator note")
        for n in notes
    )
    # Not counted against the per-ticket EXPAND cap.
    assert not any(n.startswith("scope-triage EXPAND") for n in notes)


def test_scope_triage_auto_resume_is_not_operator_resolution(
    ctx_factory, tmp_path, monkeypatch
):
    """An automatic retry embeds the block note (file name included) but
    is not an operator decision: the gate still asks the LLM."""
    ctx, t, repo = _setup_escalated_ticket(
        ctx_factory,
        tmp_path,
        f"[auto-resume 1/2] automatic retry; block note was: {_E710_ESCALATE}",
    )
    calls: list = []
    _escalating_triage(monkeypatch, calls)

    result = _run_guardrail(ctx, t, repo)

    assert len(calls) == 1
    assert "operator_resolution" not in calls[0]
    assert result.outcome is not None
    assert result.outcome.next_state is State.BLOCKED
    assert "re-escalated despite operator resume note" not in result.outcome.note


def test_scope_triage_re_escalate_after_resume_surfaces_note(
    ctx_factory, tmp_path, monkeypatch
):
    """A non-accepting resume note reaches the LLM as context, and a
    second ESCALATE carries the note in the block note (no silent loop)."""
    ctx, t, repo = _setup_escalated_ticket(
        ctx_factory, tmp_path, "please take another look"
    )
    calls: list = []
    _escalating_triage(monkeypatch, calls)

    result = _run_guardrail(ctx, t, repo)

    assert len(calls) == 1
    assert "please take another look" in calls[0]["operator_resolution"]
    assert result.outcome is not None
    assert result.outcome.next_state is State.BLOCKED
    note = result.outcome.note
    assert "re-escalated despite operator resume note" in note
    assert "please take another look" in note
    assert note.endswith(f"— out-of-scope: `{_ZIZMOR}`")


def test_scope_triage_non_resume_ready_note_is_not_operator_resolution(
    ctx_factory, tmp_path, monkeypatch
):
    """A READY note from another stage (e.g. review REQUEST_CHANGES)
    naming the escalated file is not an operator decision."""
    ctx, t, repo = _setup_escalated_ticket(ctx_factory, tmp_path, "")
    ctx.service.transition(t.id, State.CODE_REVIEW, note="review")
    ctx.service.transition(t.id, State.READY, note="zizmor.yml needs a header comment")
    t = ctx.service.get(t.id)
    calls: list = []
    _escalating_triage(monkeypatch, calls)

    result = _run_guardrail(ctx, t, repo)

    assert len(calls) == 1
    assert "operator_resolution" not in calls[0]
    assert result.outcome is not None
    assert result.outcome.next_state is State.BLOCKED
    assert "re-escalated despite operator resume note" not in result.outcome.note


def test_operator_resolution_rejecting_note_does_not_accept():
    from robotsix_mill.stages.implement.validation import _OperatorResolution

    res = _OperatorResolution(
        escalated_files=[_ZIZMOR, "b.txt"],
        notes=[("ts1", "revert zizmor.yml, it is scope creep")],
    )
    assert res.accepted_files() == {}
    res.notes.append(("ts2", "b.txt is fine"))
    assert res.accepted_files() == {"b.txt": "ts2"}
    res.notes.append(("ts3", "all confirmed in scope"))
    assert res.accepted_files() == {"b.txt": "ts2", _ZIZMOR: "ts3"}


# --- missing-context ESCALATE re-ask + command-implied lockfile (91f7) ---

_SPEC_91F7 = (
    "## Problem\n\nrobotsix-browser hand-rolls its HTTP client in "
    "`src/robotsix_browser/api.py`.\n\n## Scope\n\nMigrate it to httpx and "
    "add a probe test. Then run `uv lock`.\n"
)
_TRUNCATED = (
    "I can't tell from the truncated summary whether that import serves a "
    "probe test, I'm escalating rather than expanding or rejecting"
)


def _setup_91f7(ctx_factory, tmp_path):
    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(forge_remote_url=remote, test_command="true")
    t = _ticket(ctx)
    _write_file_map(ctx, t, "src/robotsix_browser/api.py")
    repo = ctx.service.workspace(t).dir / "repo"
    _clone_repo_to(ctx, remote, repo)
    (repo / "src" / "robotsix_browser").mkdir(parents=True)
    (repo / "src" / "robotsix_browser" / "api.py").write_text("import httpx\n")
    (repo / "uv.lock").write_text('version = 1\n[[package]]\nname = "httpx"\n')
    (repo / "tests").mkdir()
    # The import sits at the top; its only use is at line ~121, far past
    # the 40-line summary window.
    body = ["import httpx", ""] + [f"# filler {i}" for i in range(117)]
    body += ["def test_probe():", "    assert httpx.get('http://x').status_code"]
    (repo / "tests" / "test_api.py").write_text("\n".join(body) + "\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "wip")
    return ctx, t, repo


def _setup_91f7_modified(ctx_factory, tmp_path):
    """Like :func:`_setup_91f7` but the out-of-scope probe test file is
    track-MODIFIED (seeded on origin/main), so it STILL reaches the
    scope-triage LLM — a NEW test file would be intercepted by the
    stray-file gate before triage ever ran."""
    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(forge_remote_url=remote, test_command="true")
    t = _ticket(ctx)
    _write_file_map(ctx, t, "src/robotsix_browser/api.py")
    repo = ctx.service.workspace(t).dir / "repo"
    _clone_repo_to(ctx, remote, repo)
    (repo / "src" / "robotsix_browser").mkdir(parents=True)
    (repo / "src" / "robotsix_browser" / "api.py").write_text("import httpx\n")
    (repo / "uv.lock").write_text('version = 1\n[[package]]\nname = "httpx"\n')
    (repo / "tests").mkdir()
    body = ["import httpx", ""] + [f"# filler {i}" for i in range(117)]
    body += ["def test_probe():", "    assert httpx.get('http://x').status_code"]
    (repo / "tests" / "test_api.py").write_text("\n".join(body) + "\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "seed probe test on main")
    _git(repo, "push", "origin", "main")
    # Modify the probe test on the branch — the long filler keeps the
    # interesting hunk (the httpx use) far past the 40-line summary window.
    (repo / "tests" / "test_api.py").write_text("\n".join(body) + "\n# probe tweak\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "wip: modify probe test")
    return ctx, t, repo


def _call_guardrail(ctx, t, repo):
    return ImplementStage._run_scope_guardrail(
        ctx,
        t,
        repo,
        f"mill/{t.id}",
        summary="agent summary",
        ref_files=None,
        file_map={"src/robotsix_browser/api.py"},
        settings=ctx.settings,
        spec=_SPEC_91F7,
        current_feedback=None,
    )


def test_scope_guardrail_91f7_replay_expands_both_files(
    ctx_factory, tmp_path, monkeypatch
):
    """uv.lock is spec-implied (the spec says ``run `uv lock```) so it is
    NOT a stray; the brand-new ``tests/test_api.py`` is cited nowhere in
    the ticket scope and is not an allowed generated artifact, so the
    deterministic stray-file gate BLOCKS it for human review instead of
    shipping it.  Added files no longer reach scope-triage EXPAND — the
    gate owns them."""
    ctx, t, repo = _setup_91f7(ctx_factory, tmp_path)

    result = _call_guardrail(ctx, t, repo)

    assert result.action == "return"
    assert result.outcome is not None
    assert result.outcome.next_state is State.BLOCKED
    assert "stray-file gate" in result.outcome.note
    assert "tests/test_api.py" in result.outcome.note
    # The spec-implied lockfile is not a stray and must not be reported.
    assert "uv.lock" not in result.outcome.note


def test_scope_guardrail_escalate_note_never_cites_truncated_summary(
    ctx_factory, tmp_path, monkeypatch
):
    """When the full-diff re-ask still blames missing context, the BLOCKED
    note does not repeat the misleading "truncated summary" reason.  Uses a
    track-MODIFIED probe file so it still reaches scope-triage (a NEW file
    would be caught earlier by the stray-file gate)."""
    ctx, t, repo = _setup_91f7_modified(ctx_factory, tmp_path)
    import robotsix_mill.agents.scope_triage as scope_triage_mod
    from robotsix_mill.agents.scope_triage import ScopeTriageVerdict

    calls: list[bool] = []

    def _fake_triage(
        *,
        settings,
        ticket_spec,
        file_map,
        out_of_scope_files,
        diff_summaries,
        full_diffs=False,
    ):
        calls.append(full_diffs)
        return ScopeTriageVerdict(action="ESCALATE", justification=_TRUNCATED)

    monkeypatch.setattr(scope_triage_mod, "run_scope_triage_agent", _fake_triage)

    result = _call_guardrail(ctx, t, repo)

    assert calls == [False, True]
    assert result.outcome is not None
    assert result.outcome.next_state is State.BLOCKED
    assert "scope-triage ESCALATE" in result.outcome.note
    assert "truncated" not in result.outcome.note.lower()


@pytest.mark.parametrize(
    ("spec", "path", "expected"),
    [
        ("Then run `uv lock`.", "uv.lock", True),
        ("run npm install", "web/package-lock.json", True),
        ("Then run `uv lock`.", "package-lock.json", False),
        ("no commands here", "uv.lock", False),
    ],
)
def test_spec_command_implies_path(spec, path, expected):
    from robotsix_mill.stages.implement.validation_cleanup import (
        _spec_command_implies_path,
    )

    assert _spec_command_implies_path(spec, path) is expected


# --- natural-deliverable auto-accept (stray-file gate) -------------------
# Regression tests for the two blocked-ticket incidents on
# robotsix-github-workflows (2d27, 461c): the gate must auto-accept — with
# a gate notice instead of a BLOCK — the ticket's own deliverables that
# the extracted scope under-enumerates but the ticket body prescribes or
# names.


def test_stray_file_gate_auto_accepts_spec_prescribed_deliverable(
    ctx_factory, tmp_path, monkeypatch
):
    """2d27 shape: a script whose directory the spec cites via a sibling
    ("mirroring the existing scripts/check_workflow_rules.py pattern") and
    whose stem names the ticket is auto-accepted as in-scope — no BLOCK,
    no scope-triage LLM, file survives."""
    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(forge_remote_url=remote, test_command="true")
    t = _ticket(
        ctx,
        title="Add a CI guard flagging reusable python-ci inputs",
        body=(
            "Add a script (mirroring the existing "
            "scripts/check_workflow_rules.py pattern) wired as a blocking "
            "step in ci.yml."
        ),
    )
    _write_file_map(ctx, t, "a.txt")

    repo = ctx.service.workspace(t).dir / "repo"
    _clone_repo_to(ctx, remote, repo)
    (repo / "scripts").mkdir()
    (repo / "scripts" / "check_reusable_input_staleness.py").write_text(
        "print('guard')\n"
    )
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "wip deliverable")

    import robotsix_mill.agents.scope_triage as scope_triage_mod

    monkeypatch.setattr(
        scope_triage_mod,
        "run_scope_triage_agent",
        lambda **_k: (_ for _ in ()).throw(
            AssertionError("auto-accepted deliverable must not reach scope-triage")
        ),
    )

    result = ImplementStage._run_scope_guardrail(
        ctx,
        t,
        repo,
        f"mill/{t.id}",
        summary="agent summary",
        ref_files=None,
        file_map={"a.txt"},
        settings=ctx.settings,
        spec="Add a script (mirroring the existing "
        "scripts/check_workflow_rules.py pattern) wired as a blocking "
        "step in ci.yml.",
        current_feedback=None,
    )

    assert result.action == "skip_iteration"
    assert result.outcome is None
    assert (repo / "scripts" / "check_reusable_input_staleness.py").exists()
    notes = [ev.note for ev in ctx.service.history(t.id) if ev.note]
    assert any(
        "stray-file gate: auto-accepted as in-scope" in n
        and "check_reusable_input_staleness.py" in n
        for n in notes
    )


def test_stray_file_gate_auto_accepts_pytest_test_companion(
    ctx_factory, tmp_path, monkeypatch
):
    """461c shape (default pytest `python_files`): a test_*.py companion
    named after a ticket feature is auto-accepted — gate notice, no BLOCK,
    no scope-triage LLM."""
    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(forge_remote_url=remote, test_command="true")
    t = _ticket(
        ctx,
        title="Run a secret scanner on this repo's own tree in CI",
        body="Wire a secret scanner into CI as a blocking step.",
    )
    _write_file_map(ctx, t, "a.txt")

    repo = ctx.service.workspace(t).dir / "repo"
    _clone_repo_to(ctx, remote, repo)
    (repo / "tests").mkdir()
    (repo / "tests" / "test_self_secret_scan.py").write_text(
        "def test_scan():\n    assert True\n"
    )
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "wip test companion")

    import robotsix_mill.agents.scope_triage as scope_triage_mod

    monkeypatch.setattr(
        scope_triage_mod,
        "run_scope_triage_agent",
        lambda **_k: (_ for _ in ()).throw(
            AssertionError("auto-accepted test companion must not reach scope-triage")
        ),
    )

    result = ImplementStage._run_scope_guardrail(
        ctx,
        t,
        repo,
        f"mill/{t.id}",
        summary="agent summary",
        ref_files=None,
        file_map={"a.txt"},
        settings=ctx.settings,
        spec="Wire a secret scanner into CI as a blocking step.",
        current_feedback=None,
    )

    assert result.action == "skip_iteration"
    assert result.outcome is None
    assert (repo / "tests" / "test_self_secret_scan.py").exists()
    notes = [ev.note for ev in ctx.service.history(t.id) if ev.note]
    assert any(
        "stray-file gate: auto-accepted as in-scope" in n
        and "test_self_secret_scan.py" in n
        for n in notes
    )


def test_stray_file_gate_auto_accepts_repo_convention_test_name(
    ctx_factory, tmp_path, monkeypatch
):
    """The observed hyphenated convention (a repo whose pytest config sets
    `python_files = "test-*.py"`): test-check-reusable-input-staleness.py
    is discovered by the repo's own config and auto-accepted alongside its
    spec-prescribed script — together they must NOT BLOCK (the exact 2d27
    failure)."""
    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(forge_remote_url=remote, test_command="true")
    t = _ticket(
        ctx,
        title="Add a CI guard flagging reusable python-ci inputs",
        body=(
            "Add a script (mirroring the existing "
            "scripts/check_workflow_rules.py pattern), wired as a blocking "
            "step in ci.yml, with a test."
        ),
    )
    _write_file_map(ctx, t, "a.txt")

    repo = ctx.service.workspace(t).dir / "repo"
    _clone_repo_to(ctx, remote, repo)
    # The repo's OWN pytest config (``python_files = "test-*.py"``) already
    # lives on the base branch — exactly the robotsix-github-workflows
    # setup that auto-discovers the hyphenated test name.  The branch only
    # adds the ticket's deliverables.
    (repo / "pyproject.toml").write_text(
        '[tool.pytest.ini_options]\npython_files = "test-*.py"\n',
        encoding="utf-8",
    )
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "seed pytest config")
    _git(repo, "push", "origin", "main")
    (repo / "scripts").mkdir()
    (repo / "scripts" / "check_reusable_input_staleness.py").write_text(
        "print('guard')\n"
    )
    (repo / "tests").mkdir()
    (repo / "tests" / "test-check-reusable-input-staleness.py").write_text(
        "def test_guard():\n    assert True\n"
    )
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "wip deliverable + companion")

    import robotsix_mill.agents.scope_triage as scope_triage_mod

    monkeypatch.setattr(
        scope_triage_mod,
        "run_scope_triage_agent",
        lambda **_k: (_ for _ in ()).throw(
            AssertionError("no file should reach scope-triage here")
        ),
    )

    spec = (
        "Add a script (mirroring the existing "
        "scripts/check_workflow_rules.py pattern), wired as a blocking "
        "step in ci.yml, with a test."
    )
    result = ImplementStage._run_scope_guardrail(
        ctx,
        t,
        repo,
        f"mill/{t.id}",
        summary="agent summary",
        ref_files=None,
        file_map={"a.txt"},
        settings=ctx.settings,
        spec=spec,
        current_feedback=None,
    )

    assert result.action == "skip_iteration", (
        f"unexpected outcome note: {result.outcome and result.outcome.note}"
    )
    assert result.outcome is None
    assert (repo / "scripts" / "check_reusable_input_staleness.py").exists()
    assert (repo / "tests" / "test-check-reusable-input-staleness.py").exists()
    notes = [ev.note for ev in ctx.service.history(t.id) if ev.note]
    assert any("stray-file gate: auto-accepted as in-scope" in n for n in notes)


def test_stray_file_gate_still_blocks_unrelated_added_py_file(ctx_factory, tmp_path):
    """A .py file whose stem shares no token with the ticket and whose
    directory the spec never cites remains a stray → BLOCK (no weakening
    of the leak/junk backstop)."""
    remote = make_bare_repo(tmp_path)
    ctx = ctx_factory(forge_remote_url=remote, test_command="true")
    t = _ticket(ctx, title="Fix button color", body="Change the CSS.")
    _write_file_map(ctx, t, "a.txt")

    repo = ctx.service.workspace(t).dir / "repo"
    _clone_repo_to(ctx, remote, repo)
    (repo / "scripts").mkdir()
    (repo / "scripts" / "unrelated_tool.py").write_text("pass\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "wip unrelated")

    result = ImplementStage._run_scope_guardrail(
        ctx,
        t,
        repo,
        f"mill/{t.id}",
        summary="agent summary",
        ref_files=None,
        file_map={"a.txt"},
        settings=ctx.settings,
        spec="Change the CSS.",
        current_feedback=None,
    )

    assert result.action == "return"
    assert result.outcome is not None
    assert result.outcome.next_state is State.BLOCKED
    assert "stray-file gate" in result.outcome.note
    assert "unrelated_tool.py" in result.outcome.note


# --- natural-deliverable helpers (pure) ---------------------------------


def test_test_stem_extracts_feature():
    from robotsix_mill.stages.implement import validation as validation_mod

    assert (
        validation_mod._test_stem("test-check-reusable-input-staleness.py")
        == "check-reusable-input-staleness"
    )
    assert (
        validation_mod._test_stem("reusable_staleness_test.py") == "reusable_staleness"
    )
    assert validation_mod._test_stem("test_self_secret_scan.py") == "self_secret_scan"
    assert validation_mod._test_stem("test.py") == ""
    assert validation_mod._test_stem("plain_name.py") == "plain_name"


def test_name_features_ticket_token_rules():
    from robotsix_mill.stages.implement import validation as validation_mod

    # one long token, or two short ones, spotted in title/body → True
    assert validation_mod._name_features_ticket(
        "Add a CI guard flagging reusable python-ci inputs",
        "mirroring the existing scripts/check_workflow_rules.py pattern",
        "check-reusable-input-staleness",
    )
    # substring matching ("scan" inside "scanner", singular/plural)
    assert validation_mod._name_features_ticket(
        "Run a secret scanner on this repo's own tree in CI",
        "blocking step",
        "self-secret-scan",
    )
    # a single over-generic short token proves nothing
    assert not validation_mod._name_features_ticket("Add feature", "add a.txt", "stray")
    # a long token the ticket never names proves nothing either
    assert not validation_mod._name_features_ticket(
        "Fix button color", "change css", "unrelated-tool"
    )


def test_pytest_python_files_reads_repo_config(tmp_path):
    from robotsix_mill.stages.implement import validation as validation_mod

    repo = tmp_path / "repo"
    repo.mkdir()
    # pyproject.toml [tool.pytest.ini_options]
    (repo / "pyproject.toml").write_text(
        '[tool.pytest.ini_options]\npython_files = "test-*.py"\n',
        encoding="utf-8",
    )
    assert validation_mod._pytest_python_files(repo) == ("test-*.py",)
    # no python_files key → pytest's built-in defaults
    (repo / "pyproject.toml").write_text(
        "[tool.pytest.ini_options]\ntestpaths = ['tests']\n", encoding="utf-8"
    )
    assert validation_mod._pytest_python_files(repo) == ("test_*.py", "*_test.py")
    # INI fallback: pytest.ini [pytest]
    (repo / "pyproject.toml").unlink()
    (repo / "pytest.ini").write_text(
        "[pytest]\npython_files = test-*.py\n", encoding="utf-8"
    )
    assert validation_mod._pytest_python_files(repo) == ("test-*.py",)
    # no config at all → defaults
    (repo / "pytest.ini").unlink()
    assert validation_mod._pytest_python_files(repo) == ("test_*.py", "*_test.py")
