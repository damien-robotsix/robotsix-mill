"""No-change contradiction detection for the implement stage.

Extracted from :mod:`.implementation_logic` to keep that module focused.
Contains the standalone ``_run_no_change_contradiction_check`` function
(formerly ``ImplementationLogicMixin._detect_no_change_contradiction``),
which routes an empty-diff run to BLOCK (lost work) or DONE (legitimate
no-op) based on edit-claim, gitignored-edit, and formatter-reverted
signals.

The function is a plain module-level function; it receives the mixin
class as its first argument (``cls``) so it can delegate back to the
mixin helpers it depends on (``cls._finalize``,
``cls._any_repo_has_changes``, ``cls._edits_formatter_reverted``,
``cls._claimed_gitignored_edits``).
"""

from __future__ import annotations

import os
import re
import tomllib
from pathlib import Path
from typing import Any

from ...config import Settings
from ...core.models import Ticket
from ...core.states import State
from ...core.text_noop import spec_demands_code_change
from ..base import Outcome, StageContext
from ._shared import _ImplementContext, _SinglePassResult, log

# Marker prefix for the machine-readable history event emitted whenever an
# implement pass finishes with an empty diff (no PR).  The fingerprint-guard
# block note in ``phase_coordinator_preflight`` points readers at this tag.
_NO_DIFF_DIAGNOSTIC_TAG = "no-diff-diagnostic"


def _base_sha_tag(repo_dir: Path | None) -> str:
    """`` (base <sha12>)`` for an empty-diff close note, or ``""``.

    With an empty diff and no commits beyond the target, HEAD *is* the
    base the spec was found satisfied at.  Epic delivery classification
    (``runtime/worker/epic.py::_resolve_delivery``) reads it back to report
    the ``already_satisfied`` outcome with its base SHA.  Best-effort.
    """
    if repo_dir is None:
        return ""
    try:
        from ...scm.vcs import git_ops

        sha = git_ops.head_sha(Path(repo_dir)).strip()
    except Exception:
        return ""
    return f" (base {sha[:12]})" if re.fullmatch(r"[0-9a-f]{7,40}", sha) else ""


def _classify_no_diff_reason(
    short_circuit_verify: Any,
    new_msgs: bytes | None,
    no_change_needed: bool,
    no_change_rationale: str,
) -> str:
    """Best-effort classification of why a pass produced an empty diff.

    Returns one of ``no-tool-calls`` (the agent never called a tool),
    ``no-file-changes`` (it called tools — including file-mutating ones —
    yet the diff is empty), ``spec-already-satisfied`` (it explicitly
    concluded ``no_change_needed`` without touching files), or
    ``deferred-to-children`` (it concluded ``no_change_needed`` but the
    rationale defers the deliverable to child tickets / an epic breakdown,
    or reports the work blocked by the sandbox / missing network).
    ``error`` is reserved for the callers that already diagnose a hard
    failure.
    """
    total_calls = -1
    try:
        progress = short_circuit_verify.analyze_pass_progress(new_msgs)
        if isinstance(progress, dict):
            total_calls = int(progress.get("total", 0))
    except Exception:  # best-effort classification — never raise
        total_calls = -1
    try:
        edit_tools = short_circuit_verify.detect_edit_claim_contradiction(
            has_changes=False, new_messages=new_msgs
        )
    except Exception:  # best-effort classification — never raise
        edit_tools = []
    if total_calls == 0:
        return "no-tool-calls"
    if edit_tools:
        return "no-file-changes"
    if no_change_needed and no_change_rationale.strip():
        if _claims_deferred_to_children(no_change_rationale):
            return "deferred-to-children"
        return "spec-already-satisfied"
    return "no-file-changes"


def _emit_no_diff_diagnostic(
    ctx: StageContext,
    ticket: Ticket,
    reason: str,
) -> None:
    """Record a machine-readable history event explaining why an implement
    pass produced an empty diff (no file changes, no PR).

    Carries the reason classification and the Langfuse trace link so a
    human or agent can tell *why* the pass was a no-op instead of only
    seeing the opaque fingerprint-guard block note on the next attempt.

    Best-effort: any failure here is swallowed and never changes the
    stage outcome.
    """
    try:
        from ...runtime.tracing import get_current_trace_id, langfuse_trace_url

        trace_id = get_current_trace_id()
        trace_url = (
            langfuse_trace_url(trace_id, repo_config=ctx.repo_config)
            if trace_id
            else None
        )
        trace_line = f"trace: {trace_url}" if trace_url else "trace: unavailable"
        note = (
            f"[{_NO_DIFF_DIAGNOSTIC_TAG}] implement pass produced an empty diff "
            f"(no file changes, no PR).\nreason: {reason}\n{trace_line}"
        )
        ctx.service.add_history_note(ticket.id, note)
    except Exception:  # best-effort diagnostic — never changes the outcome
        log.warning(
            "%s: failed to record no-diff diagnostic",
            getattr(ticket, "id", "?"),
            exc_info=True,
        )


def _has_outstanding_review_directives(new_ic: _ImplementContext | None) -> bool:
    """True when a reviewer left directive(s) on still-open review thread(s).

    Used to reject a ``no_change_needed`` empty-diff conclusion during a
    review-rework cycle: an empty diff that claims the files are "already
    correct" while a review directive is still open is the false-state
    claim this guard exists to prevent — the reviewer explicitly asked for
    a change that does not exist at HEAD (e.g. the missing ``mkdocs.yml``
    nav entry only CI later caught, ticket 20260925T170057Z).

    Requires BOTH signals so a stray operator/author comment or an
    already-resolved thread never triggers a false block:

      * at least one open (unresolved) thread — ``open_thread_ids`` is
        non-empty (set in ``_preflight`` from comments whose ``parent_id``
        is ``None`` and ``closed_at`` is ``None``);
      * the feedback carries an actual reviewer directive — a ``[REVIEW ``
        tag, written only for ``author == 'review'`` comments in
        ``_preflight``.
    """
    if new_ic is None:
        return False
    if not getattr(new_ic, "open_thread_ids", None):
        return False
    feedback = getattr(new_ic, "feedback", None) or ""
    return "[REVIEW " in feedback


# Matches the CI-monitor draft title "CI failure: <workflow> on <branch>"
# (same shape ``ci_auto_close_runner._TITLE_RE`` anchors on).
_CI_FAILURE_TITLE_RE = re.compile(r"^CI failure: .+? on \S+$", re.IGNORECASE)


def _is_ci_failure_ticket(ticket: Any) -> bool:
    """True for tickets the CI monitor filed for a red workflow run.

    ``source == "ci"`` is authoritative; the title shape is the fallback for
    tickets whose source was rewritten (dedup/refile) but that still carry
    the monitor's title.
    """
    source = str(getattr(ticket, "source", "") or "").strip().lower()
    if source == "ci":
        return True
    title = str(getattr(ticket, "title", "") or "").strip()
    return bool(_CI_FAILURE_TITLE_RE.match(title))


def _is_ci_fix_dependency_ticket(ticket: Any) -> bool:
    """True for tickets the ci_fix OUT_OF_SCOPE verdict spawned as the fix.

    ``source == "ci_fix_dependency"`` is authoritative — such a ticket IS
    the dependency fix (there is no sibling fixer behind it), so an empty
    diff on it must be verified rather than trusted.
    """
    return (
        str(getattr(ticket, "source", "") or "").strip().lower() == "ci_fix_dependency"
    )


# Phrases that claim the failing change is owned by another ticket.  The
# ci-fix prompt tells the SOURCE ticket to "report OUT_OF_SCOPE (routed to a
# ci_fix_dependency ticket) and do not fix it in this one"; when the LLM
# echoes that into ``required_change_area`` the spawned spec self-delegates
# and its implement pass closes with an empty diff while the advisory stays
# red on main (ci-fix-noop-close-without-verifying-advisory-resolved,
# robotsix-http 20261118T180519Z-…-2dfb).  On a ci_fix_dependency ticket any
# of these is inherently self-referential — this ticket is the fix.
_SELF_DELEGATION_PHRASES: tuple[str, ...] = (
    "handled by a dedicated",
    "handled by a sibling",
    "handled by another ticket",
    "handled elsewhere",
    "handled in another ticket",
    "dedicated ci_fix_dependency ticket",
    "routed to a ci_fix_dependency ticket",
    "delegated to a dedicated",
    "delegated to a sibling",
    "another ticket will handle",
    "will be handled by",
    "to be handled by",
    "do not fix it in this one",
    "must not fix it in this one",
    "do not fix in this one",
)

# The ownership sentence ``ci_fix._spawn_or_reuse_fix`` appends to EVERY
# spawned ci_fix_dependency spec — "…must be performed BY THIS TICKET's
# implement pass … Do not treat it as handled elsewhere."  That sentence is a
# NEGATION (an instruction that this ticket IS the fix and must NOT be read as
# delegated), but it contains the bare substring "handled elsewhere", which the
# phrase set above would otherwise trip on.  On a non-lockfile (code-scanning)
# spawn there is no ``uv lock --upgrade-package`` command, so
# ``_lockfile_resolves_bump`` returns ``None`` and control falls to the phrase
# detector — without stripping the negation, every genuine empty-diff no-op
# (alert already fixed at HEAD) would BLOCK with a factually wrong
# self-delegation diagnostic through all three no-op paths
# (2026-11-18 review: code-scanning spawn, e.g. …names_untouched_alert).  Strip
# it before matching so the detector reads the spec's ACTUAL delegation claim —
# a genuine "handled by a dedicated ci_fix_dependency ticket" echo is still
# caught, only the standard negation sentence is ignored.
_SPAWNED_OWNERSHIP_NEGATION_RE = re.compile(
    r"do\s+not\s+treat\s+it\s+as\s+handled\s+elsewhere\b", re.IGNORECASE
)

# ``uv lock --upgrade-package <pkg>`` — the command a ci_fix_dependency
# ticket's spec names for a transitive-dependency advisory bump.
_UPGRADE_PACKAGE_RE = re.compile(
    r"uv\s+lock\s+--upgrade-package\s+([A-Za-z0-9][A-Za-z0-9._-]*)",
    re.IGNORECASE,
)
# The version a bump claim targets, e.g. ">=1.45.2" / "to 1.45.2" in
# "bump <pkg> to >=1.45.2 via `uv lock --upgrade-package <pkg>`".  The
# version usually PRECEDES the command, so it is searched from the first
# mention of the package rather than after the command match.  Best-effort:
# only ``x.y.z``-style versions are compared.
_CLAIMED_VERSION_RE = re.compile(
    r"(?:>=\s*|to\s+(?:>=)?\s*)v?(\d+(?:\.\d+){1,3})", re.IGNORECASE
)


def _claims_change_handled_elsewhere(*texts: str | None) -> bool:
    """True when *texts* (spec + no-change rationale) self-delegate the fix."""
    joined = " ".join((t or "").strip().lower() for t in texts)
    # The spawned spec's standard ownership sentence negates delegation — drop
    # it first so its bare "handled elsewhere" substring isn't read as a claim
    # that the failing change is handled by another ticket (it says the
    # opposite).  Without this, every genuine no-op on a non-lockfile
    # (code-scanning) spawn would be mis-blocked as self-delegation
    # (2026-11-18 review).
    joined = _SPAWNED_OWNERSHIP_NEGATION_RE.sub("", joined)
    return any(phrase in joined for phrase in _SELF_DELEGATION_PHRASES)


# Phrases that defer the deliverable to child tickets / an epic breakdown, or
# report the work blocked by the isolated sandbox / missing network.  When an
# implement pass concludes ``no_change_needed`` with an empty diff but the
# rationale says the work was merely pushed elsewhere (deferred to children) or
# couldn't be started (sandbox/network blocked), the objective is unstarted —
# closing DONE would silently strand it.  The classification and guard use this
# to distinguish "spec already satisfied" from a real deferral/block.
_DEFERRAL_PHRASES: tuple[str, ...] = (
    # Deferral to child tickets / epic breakdown.
    "deferred to a child",
    "deferred to child",
    "deferred to an epic",
    "child-task breakdown",
    "child task breakdown",
    "child ticket",
    "promote to epic",
    "epic breakdown",
    "follow-up ticket",
    "follow-up epic",
    # Sandbox / network block — the work could not even be started.
    "blocked by the sandbox",
    "blocked by sandbox",
    "no network access",
    "unreachable from the sandbox",
)


def _claims_deferred_to_children(*texts: str | None) -> bool:
    """True when *texts* defer the deliverable to children or report it
    blocked by the sandbox / missing network.

    Mirrors ``_claims_change_handled_elsewhere``: joins the texts, lowercases,
    and does case-insensitive substring matching against ``_DEFERRAL_PHRASES``.
    Pure string matching — never raises.
    """
    joined = " ".join((t or "").strip().lower() for t in texts)
    return any(phrase in joined for phrase in _DEFERRAL_PHRASES)


def _dotted_version(v: str) -> tuple[int, ...] | None:
    """``(1, 45, 2)`` for ``"1.45.2"``; ``None`` for non dotted-numeric."""
    if not re.fullmatch(r"\d+(\.\d+)*", v.strip()):
        return None
    return tuple(int(part) for part in v.strip().split("."))


def _lockfile_resolves_bump(repo_dir: Path, spec_text: str) -> bool | None:
    """Whether ``uv.lock`` in *repo_dir* already satisfies the spec's bump.

    ``True``/``False`` when the spec names a concrete
    ``uv lock --upgrade-package <pkg>`` plus an explicit target
    (``>=x.y.z`` / ``to x.y.z``) and the lock is readable; ``None`` when it
    cannot be deterministically verified here (no such claim, no explicit
    target, no ``uv.lock``, unparseable version) — callers then rely on the
    self-delegation marker check alone.
    """
    m = _UPGRADE_PACKAGE_RE.search(spec_text or "")
    if m is None:
        return None
    pkg = m.group(1).lower()
    text = spec_text or ""
    pkg_pos = text.lower().find(pkg)
    tail = text[pkg_pos:] if pkg_pos != -1 else text
    # Require an explicit target (">=x.y.z" / "to x.y.z") per the ci-fix prompt
    # template before treating a bump claim as verified.  A bare first-version
    # fallback can match the OLD (vulnerable) version the spec merely names
    # (e.g. "…1.45.1 is vulnerable… bump via `uv lock --upgrade-package <pkg>`")
    # and falsely report the lock already satisfies the bump against a still-
    # pinned old version — a false DONE.  Without an explicit target we cannot
    # deterministically verify here, so return None (2026-11-18 review).
    vm = _CLAIMED_VERSION_RE.search(tail)
    if vm is None:
        return None
    target = _dotted_version(vm.group(1))
    if target is None:
        return None
    lock_path = repo_dir / "uv.lock"
    if not lock_path.is_file():
        return None
    try:
        lock = tomllib.loads(lock_path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(lock, dict):
        return None
    entries = lock.get("package", []) or []
    if not isinstance(entries, list):
        return None
    locked: list[tuple[int, ...]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        if str(entry.get("name") or "").lower() != pkg:
            continue
        dv = _dotted_version(str(entry.get("version") or ""))
        if dv is not None:
            locked.append(dv)
    if not locked:
        return None
    return any(dv >= target for dv in locked)


def _ci_fix_dependency_noop_diag(
    ticket: Any, repo_dir: Path, spec_text: str, claim_text: str
) -> str | None:
    """Diagnostic when a ci_fix_dependency ticket must not close as a no-op.

    A ci_fix_dependency ticket is the fix the ci_fix OUT_OF_SCOPE verdict
    spawned — closing it "correct no-op" merely because the spec says the
    work is "handled elsewhere" guarantees nothing ever runs the bump
    (observed: robotsix-http 20261118T180519Z-…-2dfb).  Block unless the
    claim is concrete AND the lockfile actually carries the bump.
    """
    if not _is_ci_fix_dependency_ticket(ticket):
        return None
    # A lockfile that genuinely carries the bumped version means the advisory
    # is resolved at HEAD — close DONE even if the spec uses delegation
    # wording.  This ordering matters: the spawned spec now appends "Do not
    # treat it as handled elsewhere." (ci_fix._spawn_or_reuse_fix), and a bare
    # substring self-delegation check would fire on that exact sentence and
    # over-block every real ticket whose advisory is already fixed on main
    # (a fixed-lock ticket would strand in BLOCKED and the parked source PR
    # never auto-resume — the opposite of remediation #3, 2026-11-18 review).
    # Delegation wording only matters when the lockfile does NOT verify.
    lock_resolves = _lockfile_resolves_bump(repo_dir, spec_text)
    if lock_resolves is True:
        return None
    if lock_resolves is False:
        # Concrete contradiction — the workspace lockfile still pins the old
        # version.  Emit the accurate lockfile diagnostic rather than the
        # self-delegation one: a real spawned spec appends "Do not treat it as
        # handled elsewhere." and the substring self-delegation check would
        # otherwise fire on that negation sentence and misreport the spec as
        # delegating (it says the opposite).  The delegation heuristic is only
        # consulted when the lockfile cannot be deterministically verified.
        return (
            "[Diagnostic] implement concluded ``no_change_needed`` with an "
            "empty diff on a ci_fix_dependency ticket, but the workspace "
            "uv.lock still pins the old version the spec names for "
            "``uv lock --upgrade-package``. The advisory is not resolved, so a "
            "no-op DONE would leave the CI failure live. Run the bump in THIS "
            "ticket and commit the updated uv.lock."
        )
    # No lockfile-verifiable bump claim (e.g. a non-lockfile code-scanning
    # spawn, or a spec whose bump lacks an explicit >=x.y.z / to x.y.z
    # target): the only thing that can justify a block is genuine
    # self-delegation wording.  ``_claims_change_handled_elsewhere`` strips
    # the standard "Do not treat it as handled elsewhere." ownership sentence
    # _spawn_or_reuse_fix appends to every spawned spec, so a non-lockfile
    # spawn whose alert is already fixed at HEAD closes DONE instead of being
    # misread as delegating (2026-11-18 review).
    if _claims_change_handled_elsewhere(spec_text, claim_text):
        return (
            "[Diagnostic] implement concluded ``no_change_needed`` with an "
            "empty diff on a ci_fix_dependency ticket, but the spec/rationale "
            "says the failing change is 'handled by a dedicated ci_fix_dependency "
            "ticket' / handled elsewhere. That is self-delegation: this ticket "
            "IS the ci_fix_dependency fix the OUT_OF_SCOPE verdict spawned — "
            "there is no sibling fixer, so nothing else will run the named "
            "``uv lock --upgrade-package`` and the advisory stays unresolved on "
            "main. Perform the required change in THIS ticket (run the bump "
            "command and commit the updated uv.lock); close without a diff only "
            "if uv.lock already pins the fixed version."
        )
    return None


def _run_no_change_contradiction_check(
    cls: Any,
    ctx: StageContext,
    ticket: Ticket,
    repo_dir: Path,
    branch: str,
    settings: Settings,
    summary: str,
    spec_text: str,
    ref_files: list[str] | None,
    new_msgs: bytes | None,
    no_change_needed: bool,
    no_change_rationale: str,
    resuming: bool,
    target: str,
    extra_roots: list[Path] | None,
    *,
    short_circuit_verify: Any,
    git_ops: Any,
    target_branch_for: Any,
    attempt: int = 1,
    max_iters: int = 1,
    new_ic: _ImplementContext | None = None,
) -> _SinglePassResult | None:
    """Check for edit-claim contradictions when the diff is empty.

    An agent that invokes file-mutating tools yet claims
    ``no_change_needed`` (or produces an empty diff on a fresh
    run) is signalling lost work — BLOCK for inspection instead
    of closing DONE.  A confirmed formatter-reverted / redundant
    edit is exempt (a true no-op).

    Returns a ``_SinglePassResult`` when a contradiction is found
    (caller must return it immediately); ``None`` when the empty
    diff is legitimate and the caller should close DONE.
    """
    _ = settings  # unused in this helper
    if not cls._any_repo_has_changes(repo_dir, extra_roots, target, settings=settings):
        # Empty diff (no PR): record a diagnostic naming why, with the
        # Langfuse trace link, so the ticket is not stranded in BLOCKED with
        # only the opaque fingerprint-guard note on the next attempt.
        _emit_no_diff_diagnostic(
            ctx,
            ticket,
            _classify_no_diff_reason(
                short_circuit_verify,
                new_msgs,
                no_change_needed,
                no_change_rationale,
            ),
        )
        if no_change_needed and no_change_rationale.strip():
            # Agent explicitly signalled no_change_needed.
            edit_tools = short_circuit_verify.detect_edit_claim_contradiction(
                has_changes=False, new_messages=new_msgs
            )
            if edit_tools:
                fmt_result = cls._edits_formatter_reverted(repo_dir, new_msgs)
                if fmt_result is not True:
                    tool_list = ", ".join(edit_tools)
                    diag = (
                        f"{no_change_rationale.strip() or summary}\n\n"
                        "[Diagnostic] implement was about to close this ticket "
                        "as ``no_change_needed`` because ``git diff`` is empty "
                        f"— but the agent invoked file-mutating tools "
                        f"({tool_list}) during the run, and replaying those "
                        "edits + formatting still produced a real change (or "
                        "could not be verified). An empty diff after real edit "
                        "calls means the work did NOT persist (edits reverted, "
                        "workspace reset mid-run, or written outside the clone). "
                        "Closing as no-change would silently lose that work, so "
                        "the ticket is BLOCKED for inspection. Re-run implement; "
                        "if the spec genuinely needs no change, the agent must "
                        "reach that conclusion WITHOUT calling "
                        "write_file/edit_file/Write/Edit."
                    )
                    cls._finalize(
                        ctx,
                        ticket,
                        repo_dir,
                        branch,
                        diag,
                        ok=False,
                        reference_files=ref_files,
                        extra_roots=extra_roots,
                    )
                    return _SinglePassResult(
                        next_action="return",
                        outcome=Outcome(
                            State.BLOCKED,
                            "edit-claim contradiction (empty diff after edit calls)",
                        ),
                    )
            # Guard: spec demands a non-empty diff — closing DONE
            # would contradict the spec.
            if spec_demands_code_change(spec_text):
                diag = (
                    f"{no_change_rationale.strip()}\n\n"
                    "[Diagnostic] The spec explicitly mandates a non-empty diff "
                    "but the agent concluded no_change_needed with an empty diff. "
                    "The spec demands code changes that do not exist at HEAD; "
                    "closing as DONE would be a false positive."
                )
                cls._finalize(
                    ctx,
                    ticket,
                    repo_dir,
                    branch,
                    diag,
                    ok=False,
                    reference_files=ref_files,
                    extra_roots=extra_roots,
                )
                return _SinglePassResult(
                    next_action="return",
                    outcome=Outcome(
                        State.BLOCKED,
                        "spec demands code change but diff is empty (no_change_needed)",
                    ),
                )
            # Guard: rationale defers the deliverable to child tickets / an
            # epic breakdown (or reports the work blocked by the sandbox /
            # missing network).  A no-op DONE here would close the ticket with
            # the objective unstarted — the work was merely pushed elsewhere,
            # not satisfied.  Distinguish this from a genuine
            # ``spec-already-satisfied`` and BLOCK so the ticket files a
            # concrete follow-up instead of silently closing.
            if _claims_deferred_to_children(no_change_rationale, summary, spec_text):
                diag = (
                    f"{no_change_rationale.strip() or summary}\n\n"
                    "[Diagnostic] implement concluded ``no_change_needed`` with an "
                    "empty diff, but the rationale defers the deliverable to child "
                    "tickets / an epic breakdown (or reports the work blocked by "
                    "the sandbox / missing network). A no-op DONE would close the "
                    "ticket with the objective unstarted — the work was merely "
                    "pushed elsewhere, not satisfied. Do not report "
                    "``spec-already-satisfied`` for deferred work: file a concrete "
                    "follow-up (promote to an epic and let the breakdown agent "
                    "spawn child tickets, or open a follow-up ticket) before this "
                    "ticket may close DONE."
                )
                cls._finalize(
                    ctx,
                    ticket,
                    repo_dir,
                    branch,
                    diag,
                    ok=False,
                    reference_files=ref_files,
                    extra_roots=extra_roots,
                )
                return _SinglePassResult(
                    next_action="return",
                    outcome=Outcome(
                        State.BLOCKED,
                        "empty diff defers deliverable to children / sandbox-block "
                        "(follow-up required)",
                    ),
                )
            # Guard: rationale claims an already-shipped fix citing a commit
            # that is NOT present at origin/main — an unverified
            # merge/completion claim. Closing DONE would falsely complete a
            # ticket whose gap is still live, so route back for the real fix.
            cited_diag = short_circuit_verify.cited_fix_unverified(
                repo_dir, f"{no_change_rationale}\n{summary}"
            )
            if cited_diag:
                diag = f"{no_change_rationale.strip() or summary}\n\n[Diagnostic] {cited_diag}"
                cls._finalize(
                    ctx,
                    ticket,
                    repo_dir,
                    branch,
                    diag,
                    ok=False,
                    reference_files=ref_files,
                    extra_roots=extra_roots,
                )
                return _SinglePassResult(
                    next_action="return",
                    outcome=Outcome(
                        State.BLOCKED,
                        "unverified 'already fixed' claim (cited commit not at origin/main)",
                    ),
                )
            # Guard: the reviewer requested specific changes that are still
            # outstanding (open review thread(s)) yet the agent produced an
            # empty diff and concluded no_change_needed. "Files already in
            # their correct state" directly contradicts a live review
            # directive — closing DONE would silently drop the requested
            # work (as happened when a missing mkdocs.yml nav entry was only
            # caught hours later by CI). BLOCK for inspection instead of a
            # false DONE.
            if _has_outstanding_review_directives(new_ic):
                diag = (
                    f"{no_change_rationale.strip() or summary}\n\n"
                    "[Diagnostic] implement concluded ``no_change_needed`` with "
                    "an empty diff, but the reviewer left directive(s) on still-"
                    "open review thread(s). Claiming the files are 'already "
                    "correct' contradicts an outstanding review request; closing "
                    "DONE would silently drop the requested change. Re-run "
                    "implement and either make the requested change (verify it "
                    "lands with ``git diff``) or, if no change is genuinely "
                    "needed, reply on each open thread explaining why — do not "
                    "close as no-change while review directives are open."
                )
                cls._finalize(
                    ctx,
                    ticket,
                    repo_dir,
                    branch,
                    diag,
                    ok=False,
                    reference_files=ref_files,
                    extra_roots=extra_roots,
                )
                return _SinglePassResult(
                    next_action="return",
                    outcome=Outcome(
                        State.BLOCKED,
                        "no_change_needed with empty diff but open review directives",
                    ),
                )
            # Guard: a CI-failure ticket (filed by the CI monitor for a red
            # workflow) is only ever legitimately closed by ci-auto-close,
            # which observes a GREEN run of that workflow on the target
            # branch. An implement pass concluding ``no_change_needed`` on
            # one proves at most that the agent found nothing to edit — the
            # workflow is still red, so DONE would be a false close that
            # hides the breakage (2026-10-22: central-deploy
            # 20261022T112405Z-…-1003 "lock already pins the fixed certifi"
            # while the Trivy gate failed on the base image's pip, and
            # website 20261016T093647Z-…-c425 whose re-invocation read two
            # operator escalation comments as the test-failure block — both
            # closed DONE within 12 minutes, both workflows still red).
            # BLOCK with the rationale so a human (or the drain session)
            # diagnoses it; ci-auto-close still closes it once green.
            if _is_ci_failure_ticket(ticket):
                diag = (
                    f"{no_change_rationale.strip() or summary}\n\n"
                    "[Diagnostic] implement concluded ``no_change_needed`` with "
                    "an empty diff on a CI-failure ticket. The failing workflow "
                    "is not known to be green again, so closing DONE would hide "
                    "a live red run. The ticket stays open until ci-auto-close "
                    "observes a green run on the target branch, or a human "
                    "diagnoses the failure (the cause usually sits outside the "
                    "ticket's log tail — read the full failing step)."
                )
                cls._finalize(
                    ctx,
                    ticket,
                    repo_dir,
                    branch,
                    diag,
                    ok=False,
                    reference_files=ref_files,
                    extra_roots=extra_roots,
                )
                return _SinglePassResult(
                    next_action="return",
                    outcome=Outcome(
                        State.BLOCKED,
                        "CI-failure ticket: no_change_needed with an empty diff "
                        "while the workflow is not known to be green — "
                        "needs a human diagnosis (ci-auto-close closes it "
                        "once the workflow is green)",
                    ),
                )
            # Guard: a ci_fix_dependency ticket must not close as a "correct
            # no-op" merely because the spec text says the work is handled
            # elsewhere.  That ticket IS the fix, so an empty-diff DONE that
            # cites self-delegation (or that the uv.lock bump did not land)
            # leaves the advisory red on main and the parked source PR keeps
            # re-running CI against the same fingerprint.  Block so the pass
            # re-runs and performs the bump itself.
            ci_dep_diag = _ci_fix_dependency_noop_diag(
                ticket, repo_dir, spec_text, f"{no_change_rationale}\n{summary}"
            )
            if ci_dep_diag:
                diag = f"{no_change_rationale.strip() or summary}\n\n{ci_dep_diag}"
                cls._finalize(
                    ctx,
                    ticket,
                    repo_dir,
                    branch,
                    diag,
                    ok=False,
                    reference_files=ref_files,
                    extra_roots=extra_roots,
                )
                return _SinglePassResult(
                    next_action="return",
                    outcome=Outcome(
                        State.BLOCKED,
                        "ci_fix dependency-fix no-op without a verified "
                        "lockfile bump (spec self-delegates or uv.lock unfixed)",
                    ),
                )
            # No contradiction — close DONE.
            rationale = no_change_rationale.strip()
            short = rationale[:400] + ("…" if len(rationale) > 400 else "")
            base_tag = _base_sha_tag(repo_dir)
            cls._finalize(
                ctx,
                ticket,
                repo_dir,
                branch,
                f"no change needed{base_tag} — {rationale}",
                ok=True,
                reference_files=ref_files,
                extra_roots=extra_roots,
            )
            return _SinglePassResult(
                next_action="return",
                outcome=Outcome(State.DONE, f"no change needed{base_tag} — {short}"),
            )
        if not resuming:
            # Empty diff on a fresh run: the working tree is clean AND
            # the branch has no commits beyond ``origin/<target>`` —
            # there is genuinely nothing to merge.
            #
            # Two guards protect against silently closing real work:
            #   (a) gitignored edits — real writes into a gitignored
            #       path are invisible to ``git status`` and surface
            #       as an opaque empty diff. Closing DONE would lose
            #       deliverable work → BLOCK.
            #   (b) edit-claim contradiction — the run invoked
            #       file-mutating tools yet nothing landed (edits
            #       reverted, workspace reset mid-run, or written off
            #       clone). Closing DONE would lose that work → BLOCK.
            #       A confirmed formatter-reverted / redundant edit
            #       (``_edits_formatter_reverted`` is True) is a true
            #       no-op and is exempt.
            no_change_summary = summary or (
                "Agent finished without producing any file edits and "
                "without explanation. Check artifacts/implement_messages.json "
                "for the full transcript."
            )
            # Guard (a): gitignored-edit detector.
            ignored_hits = cls._claimed_gitignored_edits(repo_dir, new_msgs)
            if ignored_hits:
                hit_list = ", ".join(f"`{p}`" for p in ignored_hits)
                no_change_summary = (
                    f"edits landed in gitignored path(s): {hit_list} — the "
                    "files exist on disk but git cannot see them, so this "
                    "board cannot deliver them (vcs-imported / vendored "
                    "sub-tree). The spec must target git-tracked files, or "
                    "the board needs manifest-aware delivery for that "
                    f"sub-tree.\n\n{no_change_summary}"
                )
                cls._finalize(
                    ctx,
                    ticket,
                    repo_dir,
                    branch,
                    no_change_summary,
                    ok=False,
                    reference_files=ref_files,
                    extra_roots=extra_roots,
                )
                reason = " ".join(no_change_summary.split())
                return _SinglePassResult(
                    next_action="return",
                    outcome=Outcome(
                        State.BLOCKED,
                        f"no changes produced — {reason[:300]}"
                        + ("… (see implement.md)" if len(reason) > 300 else ""),
                    ),
                )
            # Guard (b): edit-claim contradiction.
            edit_tools = short_circuit_verify.detect_edit_claim_contradiction(
                has_changes=False, new_messages=new_msgs
            )
            if edit_tools and (
                cls._edits_formatter_reverted(repo_dir, new_msgs) is not True
            ):
                tool_list = ", ".join(edit_tools)
                diag = (
                    f"{no_change_summary}\n\n"
                    "[Diagnostic] implement produced an empty diff, but the "
                    f"agent invoked file-mutating tools ({tool_list}) during "
                    "the run and replaying those edits + formatting still "
                    "produced a real change (or could not be verified). An "
                    "empty diff after real edit calls means the work did NOT "
                    "persist (edits reverted, workspace reset mid-run, or "
                    "written outside the clone). Closing as no-change would "
                    "silently lose that work, so the ticket is BLOCKED for "
                    "inspection."
                )
                cls._finalize(
                    ctx,
                    ticket,
                    repo_dir,
                    branch,
                    diag,
                    ok=False,
                    reference_files=ref_files,
                    extra_roots=extra_roots,
                )
                return _SinglePassResult(
                    next_action="return",
                    outcome=Outcome(
                        State.BLOCKED,
                        "edit-claim contradiction (empty diff after edit calls)",
                    ),
                )
            # Guard: spec demands a non-empty diff — closing DONE
            # would contradict the spec.
            if spec_demands_code_change(spec_text):
                diag = (
                    f"{no_change_summary}\n\n"
                    "[Diagnostic] The spec explicitly mandates a non-empty diff, "
                    "but implement produced an empty diff on a fresh run with no "
                    "lost-work evidence. The spec demands code changes that do "
                    "not exist at HEAD; closing as DONE would be a false positive."
                )
                cls._finalize(
                    ctx,
                    ticket,
                    repo_dir,
                    branch,
                    diag,
                    ok=False,
                    reference_files=ref_files,
                    extra_roots=extra_roots,
                )
                return _SinglePassResult(
                    next_action="return",
                    outcome=Outcome(
                        State.BLOCKED,
                        "spec demands code change but diff is empty (fresh run)",
                    ),
                )
            # Guard: the summary claims an already-shipped fix citing a commit
            # that is NOT present at origin/main — an unverified
            # merge/completion claim. Route back for the real fix rather than
            # closing DONE on a gap that is still live.
            cited_diag = short_circuit_verify.cited_fix_unverified(
                repo_dir, no_change_summary
            )
            if cited_diag:
                diag = f"{no_change_summary}\n\n[Diagnostic] {cited_diag}"
                cls._finalize(
                    ctx,
                    ticket,
                    repo_dir,
                    branch,
                    diag,
                    ok=False,
                    reference_files=ref_files,
                    extra_roots=extra_roots,
                )
                return _SinglePassResult(
                    next_action="return",
                    outcome=Outcome(
                        State.BLOCKED,
                        "unverified 'already fixed' claim (cited commit not at origin/main)",
                    ),
                )
            # Guard: ci_fix_dependency no-op (fresh-run empty diff) — same
            # self-delegation / unverified-bump check as the no_change_needed
            # path above; an empty diff here also proves nothing about the
            # advisory being resolved.
            ci_dep_diag = _ci_fix_dependency_noop_diag(
                ticket, repo_dir, spec_text, no_change_summary
            )
            if ci_dep_diag:
                diag = f"{no_change_summary}\n\n{ci_dep_diag}"
                cls._finalize(
                    ctx,
                    ticket,
                    repo_dir,
                    branch,
                    diag,
                    ok=False,
                    reference_files=ref_files,
                    extra_roots=extra_roots,
                )
                return _SinglePassResult(
                    next_action="return",
                    outcome=Outcome(
                        State.BLOCKED,
                        "ci_fix dependency-fix no-op without a verified "
                        "lockfile bump (fresh run)",
                    ),
                )
            # Genuine no-op: clean working tree, no commits beyond the
            # base, no gitignored writes, no lost edits. The spec is
            # already satisfied — terminate DONE instead of looping.
            done_note = (
                "already satisfied — no changes needed (empty diff vs "
                f"base){_base_sha_tag(repo_dir)}"
            )
            cls._finalize(
                ctx,
                ticket,
                repo_dir,
                branch,
                f"{done_note}\n\n{no_change_summary}",
                ok=True,
                reference_files=ref_files,
                extra_roots=extra_roots,
            )
            log.info(
                "%s: empty diff on fresh run with no lost work — DONE "
                "(already satisfied)",
                ticket.id,
            )
            return _SinglePassResult(
                next_action="return",
                outcome=Outcome(State.DONE, done_note),
            )
        # Resuming with empty diff: the branch already satisfied the
        # spec in a prior session and the current pass contributed
        # no new edits.  Route to DONE — just like the fresh-run
        # path above — instead of falling through to
        # _verify_repo_changes (which would block on zero tool calls
        # or route to CODE_REVIEW with an empty diff that delivers
        # nothing).
        if resuming:
            # Apply the same edit-claim contradiction guard as the
            # fresh-run path — an agent that called edit tools is
            # signalling lost work.
            edit_tools_rs = short_circuit_verify.detect_edit_claim_contradiction(
                has_changes=False, new_messages=new_msgs
            )
            if edit_tools_rs and (
                cls._edits_formatter_reverted(repo_dir, new_msgs) is not True
            ):
                tool_list = ", ".join(edit_tools_rs)
                diag = (
                    f"{summary or 'Agent finished without producing file edits.'}\n\n"
                    "[Diagnostic] implement produced an empty diff on a resuming "
                    f"run, but the agent invoked file-mutating tools ({tool_list}) "
                    "and replaying those edits + formatting still produced a real "
                    "change (or could not be verified).  Blocking for inspection."
                )
                cls._finalize(
                    ctx,
                    ticket,
                    repo_dir,
                    branch,
                    diag,
                    ok=False,
                    reference_files=ref_files,
                    extra_roots=extra_roots,
                )
                return _SinglePassResult(
                    next_action="return",
                    outcome=Outcome(
                        State.BLOCKED,
                        "edit-claim contradiction "
                        "(empty diff after edit calls on resume)",
                    ),
                )
            # Guard: spec demands a non-empty diff — closing DONE
            # would contradict the spec.
            if spec_demands_code_change(spec_text):
                diag = (
                    f"{summary or 'Agent found no work to do.'}\n\n"
                    "[Diagnostic] The spec explicitly mandates a non-empty diff, "
                    "but implement produced an empty diff on a resuming run. "
                    "The spec demands code changes that do not exist at HEAD; "
                    "closing as DONE would be a false positive."
                )
                cls._finalize(
                    ctx,
                    ticket,
                    repo_dir,
                    branch,
                    diag,
                    ok=False,
                    reference_files=ref_files,
                    extra_roots=extra_roots,
                )
                return _SinglePassResult(
                    next_action="return",
                    outcome=Outcome(
                        State.BLOCKED,
                        "spec demands code change but diff is empty (resume)",
                    ),
                )
            # Guard: ci_fix_dependency no-op (resume with empty diff) — same
            # self-delegation / unverified-bump check; a resumed empty diff
            # from a prior session still does not resolve the advisory.
            ci_dep_diag = _ci_fix_dependency_noop_diag(
                ticket, repo_dir, spec_text, summary or ""
            )
            if ci_dep_diag:
                diag = f"{summary or 'Agent found no work to do.'}\n\n{ci_dep_diag}"
                cls._finalize(
                    ctx,
                    ticket,
                    repo_dir,
                    branch,
                    diag,
                    ok=False,
                    reference_files=ref_files,
                    extra_roots=extra_roots,
                )
                return _SinglePassResult(
                    next_action="return",
                    outcome=Outcome(
                        State.BLOCKED,
                        "ci_fix dependency-fix no-op without a verified "
                        "lockfile bump (resuming run)",
                    ),
                )
            resume_done_note = (
                "already satisfied — no changes needed "
                "(resuming with empty diff vs base)"
            )
            cls._finalize(
                ctx,
                ticket,
                repo_dir,
                branch,
                f"{resume_done_note}\n\n{summary or 'Agent found no work to do.'}",
                ok=True,
                reference_files=ref_files,
                extra_roots=extra_roots,
            )
            log.info(
                "%s: empty diff on resuming run with no lost work — "
                "DONE (already satisfied)",
                ticket.id,
            )
            return _SinglePassResult(
                next_action="return",
                outcome=Outcome(State.DONE, resume_done_note),
            )
    # Resuming with a clean working tree but branch already ahead
    # of target: prior passes landed the implementation and the
    # current pass found nothing more to do.  Route to DONE instead
    # of falling through to CODE_REVIEW (which would re-review the
    # same prior work and loop back, burning spawn budget).
    _working_tree_clean = not git_ops.has_changes(repo_dir)
    if _working_tree_clean and extra_roots:
        for _rp in extra_roots:
            if _rp != repo_dir and git_ops.has_changes(_rp):
                _working_tree_clean = False
                break
    if resuming and _working_tree_clean:
        # Edit-claim contradiction guard: an agent that called
        # edit tools on a resume-with-ahead branch is signalling
        # lost work — those edits didn't land in the working tree.
        edit_tools_rs = short_circuit_verify.detect_edit_claim_contradiction(
            has_changes=False, new_messages=new_msgs
        )
        # ...unless every file it touched is ALREADY changed on the branch.
        # Then the edits were an idempotent re-application of work a prior
        # pass committed, which is the normal shape of a resume, not a
        # loss. Blocking those stranded 7 tickets across five boards
        # (observed 2026-08-02..08-07), five of them on this exact path.
        _target = target_branch_for(ctx.settings, ctx.repo_config)
        _branch_changed = git_ops.changed_source_files(repo_dir, _target)
        _already_landed = short_circuit_verify.claimed_edits_already_on_branch(
            new_messages=new_msgs,
            branch_changed_files=_branch_changed,
        )
        if _already_landed and edit_tools_rs:
            log.info(
                "%s: edit-claim contradiction suppressed — every claimed "
                "edit (%s) is already present in the branch's diff vs %s "
                "(idempotent re-application on resume)",
                ticket.id,
                ", ".join(edit_tools_rs),
                _target,
            )
        # A branch that already carries committed work is not "lost work",
        # even when one claimed path is missing from its diff.  The guard
        # below asks whether EVERY claimed edit landed; a single stray path
        # — a changelog fragment a later pass renamed away, a file the agent
        # wrote and then reverted — flipped that to False and blocked the
        # whole ticket.  Measured on 2026-08-13: four of the five tickets
        # blocked on this path had 2-4 commits and 2-6 changed files sitting
        # in their workspace, stranded (robotsix-chat a78d/a801/3f3e,
        # robotsix-mill 8b2c).  The fifth (959e) had an empty branch, which
        # is the shape the guard is actually for — so gate on that instead
        # and let a branch with real commits flow on to CODE_REVIEW →
        # deliver, exactly as the fall-through below already intends.
        # ``changed_source_files`` returns [] on any git error, so an
        # unreadable branch still blocks: the guard fails closed as before.
        if edit_tools_rs and not _already_landed and _branch_changed:
            # Name the paths that failed the all()-check, so the next
            # reader sees which edit went missing rather than only that
            # one did. ``detect_missing_claimed_files`` is deliberately
            # narrower (it reports only files the summary asserts as
            # landed), so it is the wrong lens for this log line.
            _on_branch = {os.path.basename(f) for f in _branch_changed if f}
            _absent = sorted(
                base
                for base in short_circuit_verify.run_claimed_edited_paths(new_msgs)
                if base not in _on_branch
            )
            log.warning(
                "%s: claimed edit(s) absent from the branch diff vs %s (%s), "
                "but the branch carries %d changed file(s) across real "
                "commits — proceeding to review rather than blocking",
                ticket.id,
                _target,
                ", ".join(_absent) or "none",
                len(_branch_changed),
            )
        if (
            edit_tools_rs
            and not _already_landed
            and not _branch_changed
            and (cls._edits_formatter_reverted(repo_dir, new_msgs) is not True)
        ):
            tool_list = ", ".join(edit_tools_rs)
            diag = (
                f"{summary or 'Agent finished without producing file edits.'}\n\n"
                "[Diagnostic] implement produced no new working-tree changes "
                "on a resuming run that already has prior commits, but the "
                f"agent invoked file-mutating tools ({tool_list}) and "
                "replaying those edits + formatting still produced a real "
                "change (or could not be verified).  Blocking for inspection."
            )
            cls._finalize(
                ctx,
                ticket,
                repo_dir,
                branch,
                diag,
                ok=False,
                reference_files=ref_files,
                extra_roots=extra_roots,
            )
            return _SinglePassResult(
                next_action="return",
                outcome=Outcome(
                    State.BLOCKED,
                    "edit-claim contradiction "
                    "(empty diff after edit calls on resume-with-ahead)",
                ),
            )
        # Branch is ahead of target with a clean working tree on a
        # resuming run — prior passes already committed the work.
        # Instead of short-circuiting to DONE (which strands the
        # WIP commits — they never reach deliver, no PR is opened),
        # return None to let the normal flow proceed through
        # _verify_repo_changes → CODE_REVIEW → deliver. The deliver
        # stage will detect the ahead-of-target commits, push, and
        # create the PR.
        log.info(
            "%s: clean working tree on resuming run with branch ahead — "
            "proceeding to deliver (not DONE; WIP commits need to land)",
            ticket.id,
        )
        return None
    return None
