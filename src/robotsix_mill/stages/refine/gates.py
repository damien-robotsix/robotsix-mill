"""Pre-refine gate phases for the refine stage.

A mixin (:class:`RefineGatesMixin`) holding the cheap, deterministic-or-
single-LLM-call guards that run *before* the expensive refine agent:
dedup / already-done, in-flight advisory, freshness, and obsolescence.
These are mixed into :class:`RefineStage` (in ``core.py``); they call the
pure helpers from :mod:`.helpers` and the agent modules from
:mod:`...agents`.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from ...agents import freshness, obsolescence
from ...config import Settings
from ...core.models import SourceKind, Ticket
from ...core.states import State
from ...core.workspace import Workspace
from ..base import Outcome, StageContext
from ._ci_lint_parity import ci_lint_parity_restores_existing_check
from ._gates_dedup import (
    _is_valid_dedup_target,
    _run_dedup_guard,
    _run_inflight_advisory,
    _verify_advisory_dedup,
)
from ._triage import is_sendback_reentry
from .helpers import (
    DEDUP_ALREADY_DONE_PREFIX,
    FRESHNESS_STALE_PREFIX,
    OBSOLESCENCE_GAP_PREFIX,
    SCOPE_TRIAGE_REPO_AWARENESS_GATE_PREFIX,
    STANDARDS_GATE_PREFIX,
    WORKFLOW_PORTABILITY_GATE_PREFIX,
    log,
)

# Distinctive mill-pipeline tokens.  When one of these appears in a draft
# but is absent from the target repo, the draft almost certainly targets
# the mill itself and was filed against the wrong board.  These are
# deliberately narrow — single generic English words ("fix", "test",
# "config", "implement", "review", …) are handled separately via the
# stage-phrase patterns below, never matched bare.
_SCOPE_TRIAGE_DOMAIN_TOKENS: tuple[str, ...] = (
    "ci_fix",
    "ci_fix_codeql",
    "ci_transient",
    "dependency_fix",
    "scope_triage",
    "scope-triage",
    "epic_breakdown",
    "epic_status",
    "doc_classifier",
    "spec-review",
    "codeql_fp_triage",
    "review_revision",
    "reviewer-agreement",
    "meta_triage",
    "robotsix_mill",
    "robotsix-mill",
    "file_map",
    "max_memory_chars",
    "coordinator_max_tool_calls",
    "run_coordinator",
    "agent_definitions",
)

# Mill stage names that are also ordinary English words.  These are only
# flagged when used in the mill sense — "<name> stage" / "<name> agent" —
# so a draft about "implementing a feature" or a "document update" is not
# mistaken for a mill mis-route.
_SCOPE_TRIAGE_STAGE_NAMES: tuple[str, ...] = (
    "ci_fix",
    "ci_fix_codeql",
    "ci_transient",
    "dependency_fix",
    "scope_triage",
    "scope-triage",
    "epic_breakdown",
    "epic_status",
    "refine",
    "triage",
    "implement",
    "review",
    "document",
    "deliver",
    "answer",
    "retrospect",
    "merge",
    "rebase",
)

_SCOPE_TRIAGE_STAGE_PHRASE_RE = re.compile(
    r"\b("
    + "|".join(re.escape(name) for name in _SCOPE_TRIAGE_STAGE_NAMES)
    + r")\s+(?:stage|agent)\b",
    re.IGNORECASE,
)

# Repo-local mill-onboarding tickets legitimately cite mill concepts:
# their deliverable is a ``.robotsix-mill/`` config or presence file that
# lives inside the *target repo's own tree* (e.g. onboarding a service
# repo with ``.robotsix-mill/config.yaml`` + ``.robotsix-mill/periodic/
# *.yaml`` presence files).  When a draft references such a path, the
# mill-domain tokens it mentions describe files it is *adding to this
# repo*, not a mill construct filed against the wrong board — so the
# repo-awareness gate must not reject it as a mis-route.
_ROBOTSIX_MILL_LOCAL_PATH_RE = re.compile(r"\.robotsix-mill/", re.IGNORECASE)

# File-path-shaped tokens a draft may name (``.github/workflows/x.yml``,
# ``docker-release.yml``).  When one of them exists in the target repo's
# tree, the requested change demonstrably targets this repo and the
# vocabulary heuristic below is skipped.
_SCOPE_TRIAGE_PATH_RE = re.compile(r"[\w./-]*\w\.[A-Za-z][A-Za-z0-9]{0,9}\b")

# Narrative sentences that say WHO reported a gap or WHICH stage spawned
# the ticket ("Reported by the implement agent", "filed by the review
# agent's report_issue").  Pipeline vocabulary there is provenance, not
# the requested change, so these sentences are ignored when extracting
# mill-domain terms.
_SCOPE_TRIAGE_NARRATIVE_RE = re.compile(
    r"\b(?:reported|re-filed|filed|spawned|raised|surfaced|lineage|"
    r"report_issue|on behalf of|follow-up)\b",
    re.IGNORECASE,
)
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")

# Pasted CI log tails / event payloads and bot identities are evidence,
# not the requested change: a GitHub event payload's ``sender`` block
# names ``robotsix-mill[bot]`` / ``github.com/apps/robotsix-mill`` on
# every repo the mill touches.  Strip them before scanning for terms.
_SCOPE_TRIAGE_FENCED_BLOCK_RE = re.compile(
    r"(`{3,}|~{3,})[^\n]*\n.*?(?:^\1[ \t]*$|\Z)", re.DOTALL | re.MULTILINE
)
_SCOPE_TRIAGE_BOT_IDENTITY_RE = re.compile(
    r"(?:https?://)?github\.com/apps/[\w.-]+|[\w.-]+\[bot\]", re.IGNORECASE
)

# Board suggested in a parked wrong-board verdict: mill-internal
# concepts belong on the mill's own board.
_SCOPE_TRIAGE_SUSPECTED_BOARD = "robotsix-mill"


def _named_path_in_repo(text: str, repo_dir: Path) -> str | None:
    """Return the first path named in *text* that exists in *repo_dir*.

    A bare file name (``docker-release.yml``) matches any tracked file
    with that basename; a path with a directory part must match a
    tracked path exactly (or as a suffix).  Only ``git ls-files`` output
    is compared — the draft's text never reaches the filesystem.
    """
    candidates = {
        m.group(0).removeprefix("./") for m in _SCOPE_TRIAGE_PATH_RE.finditer(text)
    }
    candidates.discard("")
    if not candidates:
        return None
    result = subprocess.run(
        ["git", "-C", str(repo_dir), "ls-files", "-z"],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        return None
    tracked = [f for f in result.stdout.split("\0") if f]
    for cand in sorted(candidates):
        for f in tracked:
            if f == cand or f.endswith("/" + cand):
                return cand
    return None


def _requested_change_text(text: str) -> str:
    """Drop provenance/narrative sentences, keeping the requested change.

    Fenced blocks (CI log tails) and bot logins / GitHub App URLs are
    removed first — they are evidence, not the change.
    """
    text = _SCOPE_TRIAGE_FENCED_BLOCK_RE.sub("\n", text)
    text = _SCOPE_TRIAGE_BOT_IDENTITY_RE.sub(" ", text)
    return "\n".join(
        sentence
        for sentence in _SENTENCE_SPLIT_RE.split(text)
        if not _SCOPE_TRIAGE_NARRATIVE_RE.search(sentence)
    )


class RefineGatesMixin:
    """Pre-refine gate staticmethods mixed into :class:`RefineStage`."""

    # Dedup & in-flight advisory cluster lives in ._gates_dedup; re-imported
    # here so RefineGatesMixin (and RefineStage) keep the same staticmethod API.
    _run_dedup_guard = staticmethod(_run_dedup_guard)
    _is_valid_dedup_target = staticmethod(_is_valid_dedup_target)
    _run_inflight_advisory = staticmethod(_run_inflight_advisory)
    _verify_advisory_dedup = staticmethod(_verify_advisory_dedup)

    @staticmethod
    def _run_freshness_gate(
        ctx: StageContext,
        ticket: Ticket,
        draft: str,
        repo_dir: Path | None,
        s,
    ) -> Outcome | None:
        """Run the deterministic freshness gate (best-effort).

        Returns ``None`` when the cited evidence is confirmed fresh or
        the gate is disabled / not applicable, signalling that refine
        should proceed.  Returns ``Outcome(State.DONE, ...)`` when the
        cited evidence cannot be verified on HEAD — the ticket is stale
        or hallucinated and should be short-circuited.

        The gate is gated behind ``freshness_gate_enabled`` (default
        ``False``, opt-in).  When enabled, it extracts file paths from
        the draft and verifies them against the cloned repo.  If the
        draft cites multiple files and the majority cannot be found,
        the ticket is likely stale.
        """
        if not s.freshness_gate_enabled:
            return None

        if not draft or len(draft) < 50:
            log.debug(
                "%s: trivial draft (%d chars), skipping freshness gate",
                ticket.id,
                len(draft),
            )
            return None

        try:
            result = freshness.run_freshness_check(
                draft=draft,
                repo_dir=repo_dir,
            )
        except Exception:
            log.warning(
                "%s: freshness check failed, proceeding with refine",
                ticket.id,
                exc_info=True,
            )
            return None

        if result.get("stale"):
            reason = result.get("reason", "cited evidence not found on HEAD")
            log.info(
                "%s: freshness gate flagged as stale — %s",
                ticket.id,
                reason,
            )
            # Discarded drafts go to DONE so retrospect still analyses
            # them — same pattern as the dedup guard.
            return Outcome(
                State.DONE,
                f"{FRESHNESS_STALE_PREFIX} — {reason}",
            )

        log.debug(
            "%s: freshness gate passed — %s",
            ticket.id,
            result.get("reason", ""),
        )
        return None

    @staticmethod
    def _run_deliverable_exists_gate(
        ctx: StageContext,
        ticket: Ticket,
        draft: str,
        repo_dir: Path | None,
        s: Settings,
    ) -> Outcome | None:
        """Close a remediation draft whose file-to-create already exists.

        Deterministic (no LLM): when every "Create new … file: <path>"
        deliverable in the draft exists at the target branch HEAD, return
        ``Outcome(State.DONE, "already satisfied — …")`` with the base SHA
        and introducing commit, so implement is never enqueued.  Skipped
        for user-authored drafts (deliberate human intent), meta-board
        tickets, and tickets that already carry an implementation branch.
        """
        if ticket.source == SourceKind.USER or ticket.board_id == "meta":
            return None
        if ticket.branch:
            return None
        from ...config import target_branch_for
        from .deliverable_exists import check_deliverables_exist

        try:
            note = check_deliverables_exist(
                draft, repo_dir, target_branch_for(s, ctx.repo_config)
            )
        except Exception:
            log.warning(
                "%s: deliverable-exists gate failed, proceeding with refine",
                ticket.id,
                exc_info=True,
            )
            return None
        if note is None:
            return None
        log.info("%s: deliverable-exists gate — %s", ticket.id, note)
        return Outcome(State.DONE, note)

    @staticmethod
    def _run_obsolescence_gate(
        ctx: StageContext,
        ticket: Ticket,
        draft: str,
        repo_dir: Path | None,
        s: Settings,
    ) -> Outcome | None:
        """Run the LLM-based obsolescence gate (best-effort).

        For a *spawned* follow-up/corrective draft, re-evaluate whether
        the cited evidence gap (a missing doc section, a still-listed
        dependency, a grep that should return nothing) still exists on
        HEAD.  When the gap was already resolved in place by a
        parallel/parent ticket, short-circuit the draft straight to
        ``DONE`` before any refine LLM budget is spent.

        Returns ``None`` (proceed) when the gate is disabled, the draft
        is trivial, the ticket is user-authored, the check fails, or the
        gap is confirmed to still exist.  Returns
        ``Outcome(State.DONE, ...)`` when the gap is already resolved.

        The gate is gated behind ``obsolescence_gate_enabled`` (default
        ``False``, opt-in).  User-authored drafts reflect deliberate
        human intent and are never auto-closed — the gate targets the
        spawned follow-up/corrective drafts (retrospect, agent,
        review-spawned) that make up the Evidence population.
        """
        if not s.obsolescence_gate_enabled:
            return None

        if not draft or len(draft) < 50:
            log.debug(
                "%s: trivial draft (%d chars), skipping obsolescence gate",
                ticket.id,
                len(draft),
            )
            return None

        if ticket.source == SourceKind.USER:
            log.debug(
                "%s: user-authored draft, skipping obsolescence gate",
                ticket.id,
            )
            return None

        try:
            result = obsolescence.run_obsolescence_check(
                settings=s,
                draft_title=ticket.title,
                draft_body=draft,
                repo_dir=repo_dir,
            )
        except Exception:
            log.warning(
                "%s: obsolescence check failed, proceeding with refine",
                ticket.id,
                exc_info=True,
            )
            return None

        if result.get("obsolete"):
            reason = result.get("reason", "cited gap already resolved on HEAD")
            log.info(
                "%s: obsolescence gate flagged as obsolete — %s",
                ticket.id,
                reason,
            )
            # Discarded drafts go to DONE so retrospect still analyses
            # them — same pattern as the freshness/dedup gates.
            return Outcome(
                State.DONE,
                f"{OBSOLESCENCE_GAP_PREFIX} — {reason}",
            )

        log.debug(
            "%s: obsolescence gate passed — %s",
            ticket.id,
            result.get("reason", ""),
        )
        return None

    @staticmethod
    def _run_workflow_portability_gate(
        ctx: StageContext,
        ticket: Ticket,
        draft: str,
        title: str,
    ) -> Outcome | None:
        """Deterministic workflow-portability gate — reject tickets that
        propose enabling an internal (non-portable) periodic workflow on a
        non-mill repo.

        Inspects the draft for ``.robotsix-mill/periodic/<name>.yaml``
        presence-file patterns and cross-references every matched
        ``<name>`` against the data-driven portability map.  Internal
        workflows proposed for managed repos are short-circuited to
        ``DONE`` before any LLM budget is spent.

        Returns ``None`` when the draft does not propose an internal
        workflow on a non-mill repo (fall through to normal refine).
        """
        import re

        # Only gate non-mill boards — internal workflows ARE valid for mill.
        if ticket.board_id == "robotsix-mill":
            return None

        text = f"{title}\n{draft}"

        for m in re.finditer(r"\.robotsix-mill/periodic/([a-z][a-z0-9_]*)\.yaml", text):
            name = m.group(1)
            from ...agents.workflow_portability import _BUILTIN_KINDS, is_portable

            if name in _BUILTIN_KINDS and not is_portable(name):
                log.info(
                    "%s: workflow-portability gate — draft proposes enabling "
                    "internal workflow %r on non-mill board %r; short-circuiting",
                    ticket.id,
                    name,
                    ticket.board_id,
                )
                return Outcome(
                    State.DONE,
                    f"{WORKFLOW_PORTABILITY_GATE_PREFIX} {name!r} is not portable — "
                    "cannot be enabled on a managed repo via a "
                    ".robotsix-mill/periodic/ presence file",
                )

        return None

    @staticmethod
    def _run_scope_triage_repo_awareness_gate(
        ctx: StageContext,
        ticket: Ticket,
        draft: str,
        title: str,
        repo_dir: Path | None,
    ) -> Outcome | None:
        """Deterministic repo-awareness gate — reject mis-routed drafts.

        Extracts mill-pipeline domain terms from the spec (distinctive
        tokens such as ``ci_fix`` and stage-name phrases such as
        ``implement stage``) and greps the target repo for each one.
        A term that appears in the spec but not anywhere in the repo
        means the draft targets a mill construct the repo does not
        contain — the ticket was almost certainly filed against the
        wrong board, so it is short-circuited before any LLM budget is
        spent.

        Generic words ("fix", "test", "config", …) are never flagged;
        only curated mill-specific tokens and ``<stage> stage`` /
        ``<stage> agent`` phrases are checked, so a draft about adding
        a new feature or fixing a bug passes through untouched.

        Concrete paths the draft names are checked first: when one of
        them exists in the repo tree the change targets this repo and
        the gate passes.  Pipeline vocabulary in narrative sentences
        (who reported the gap, which stage spawned the ticket) is
        neutral — only the requested change is scanned.

        A wrong-board verdict closes a user-filed ticket (DONE) but
        parks an agent-filed one (``report_issue``, review follow-ups —
        any ``source != user``) at ``HUMAN_ISSUE_APPROVAL`` naming the
        suspected board, so a heuristic miss never silently discards it.

        Returns ``None`` when no domain term is detected, the repo
        cannot be grepped, a named path exists in the repo, or every
        detected term is present in the repo (fall through to normal
        refine).
        """
        # Meta-board tickets are cross-repo by design: the mill concepts
        # they cite legitimately live in one of the OTHER cloned repos,
        # so a single-repo grep cannot prove a mis-route.  Skip.
        if ticket.board_id == "meta":
            return None

        # CI-failure tickets are filed on the board of the repo whose
        # workflow failed, so they cannot be on the wrong board.
        if ticket.source == SourceKind.CI:
            return None

        text = f"{title}\n{draft}"

        # Repo-local mill-onboarding tickets (their deliverable is a
        # ``.robotsix-mill/`` config or presence file inside this repo's
        # own tree) legitimately reference mill concepts.  Skip the gate
        # so they are not auto-closed as mis-routed — the non-portable
        # periodic case is already caught earlier by the
        # workflow-portability gate.
        if _ROBOTSIX_MILL_LOCAL_PATH_RE.search(text):
            return None

        # Cannot prove a mis-route without a repo to grep — fall through
        # and let the triage classifier (which has explore/read_file
        # tools) handle grounding verification.
        if repo_dir is None or not (repo_dir / ".git").exists():
            return None

        # Concrete paths beat vocabulary: a draft naming a file that
        # exists in this repo targets this repo.
        named = _named_path_in_repo(text, repo_dir)
        if named is not None:
            log.debug(
                "%s: scope-triage repo-awareness gate — named path %r exists "
                "in the repo; in scope",
                ticket.id,
                named,
            )
            return None

        change_text = _requested_change_text(text)
        needles: list[str] = []
        for token in _SCOPE_TRIAGE_DOMAIN_TOKENS:
            if re.search(rf"\b{re.escape(token)}\b", change_text, re.IGNORECASE):
                needles.append(token)
        needles.extend(
            m.group(0) for m in _SCOPE_TRIAGE_STAGE_PHRASE_RE.finditer(change_text)
        )

        if not needles:
            return None

        for needle in needles:
            result = subprocess.run(
                ["git", "-C", str(repo_dir), "grep", "-q", "-I", "-i", "-e", needle],
                capture_output=True,
                text=True,
            )
            if result.returncode == 0:
                continue  # term exists in the repo — not a mis-route
            if result.returncode == 1:
                log.info(
                    "%s: scope-triage repo-awareness gate — %r appears in "
                    "the spec but not in the repo; rejecting as mis-routed",
                    ticket.id,
                    needle,
                )
                if ticket.source != SourceKind.USER:
                    # Agent-filed tickets (report_issue, review
                    # follow-ups) park for a human instead of closing:
                    # DONE is terminal, and a heuristic miss would
                    # silently discard an in-scope change.
                    return Outcome(
                        State.HUMAN_ISSUE_APPROVAL,
                        f"{SCOPE_TRIAGE_REPO_AWARENESS_GATE_PREFIX} {needle!r} "
                        "is a mill pipeline concept that does not appear in "
                        "this repository — suspected wrong board (suspected "
                        f"board: {_SCOPE_TRIAGE_SUSPECTED_BOARD}); parked for "
                        "human review",
                    )
                return Outcome(
                    State.DONE,
                    f"{SCOPE_TRIAGE_REPO_AWARENESS_GATE_PREFIX} {needle!r} is a "
                    "mill pipeline concept that does not appear in this "
                    "repository — the ticket was likely filed against the "
                    "wrong board; rejecting before implement",
                )
            # Any other exit code is a git error (e.g. no commits yet) —
            # treat as "cannot verify" and keep checking / fall through.
            log.debug(
                "%s: scope-triage repo-awareness grep for %r errored (%d) — "
                "falling through",
                ticket.id,
                needle,
                result.returncode,
            )

        return None

    @staticmethod
    def _run_doc_only_gate(
        ctx: StageContext,
        ticket: Ticket,
        draft: str,
        title: str,
        ws: Workspace,
        s: Settings,
    ) -> Outcome | None:
        """Deterministic doc-only gate — skip refine for documentation-only changes.

        When every file path extracted from the draft is a docs/Markdown
        path (``docs/**``, ``*.md``, ``CHANGELOG.md``) with no code/config
        files (``.py``, ``.ts``, ``.js``, ``.yaml``, ``.yml``), short-circuit
        directly to READY with a templated verdict — no LLM calls.  Returns
        ``None`` when the draft is not doc-only (fall through to normal refine).
        """
        from . import _reconcile
        from .helpers import _is_doc_only_change

        if not _is_doc_only_change(draft, title):
            return None

        # Mirror the artifact writes from _triage_outcome for
        # traceability (draft-original.md + empty file_map.json).
        (ws.artifacts_dir / "draft-original.md").write_text(
            draft if draft else "(title-only ticket, no body provided)",
            encoding="utf-8",
        )
        _reconcile.write_file_map(ws, [], only_if_absent=True)

        return Outcome(
            State.READY,
            "Documentation-only change; no code review needed",
        )

    @staticmethod
    def _run_pre_refine_classifier(
        ctx: StageContext,
        ticket: Ticket,
        draft: str,
        repo_dir: Path | None,
        extra_roots: list[Path] | None,
        title: str,
        ws: Workspace,
        s: Settings,
        reviewer_comments: str | None,
    ) -> Outcome | None:
        """Run the combined pre-refine classifier (single LLM call).

        Replaces the serial standards_gate + triage + dedup calls with
        a single structured-output LLM call.  Returns an :class:`Outcome`
        to short-circuit, or ``None`` to fall through to the refine agent.

        The classifier returns:
        - standards_violation: if True, short-circuit to HUMAN_ISSUE_APPROVAL
          (a human gate — never DONE, which is terminal and silently
          discards the ticket on an over-strict verdict)
        - triage_decision: SKIP/NO_CHANGE/REFINE/MIGRATE
        - duplicate_of/already_done: if set, short-circuit to DONE
        - complexity/trivial_scope: persisted for the refine agent
        """
        from ...agents.pre_refine_classifier import run_pre_refine_classifier
        from ...agents.refine_triage import TriageResult
        from ...agents.standards import fetch_standards_context
        from . import _reconcile

        # LLM-free deterministic pre-checks (doc-only draft, prior
        # triage-SKIP verdict, prescriptive code-complete spec) — same
        # gating as the legacy triage: only for enabled triage and no
        # reviewer sendback (human-flagged changes always refine).
        from ._triage import deterministic_triage_pre_checks

        if s.refine_triage_enabled and not reviewer_comments:
            outcome = deterministic_triage_pre_checks(ctx, ticket, draft, ws, s)
            if outcome is not None:
                return outcome

        # Honor the legacy config gates for the reviewer-agreement guard:
        # it can be disabled outright, and a delta-reuse sendback must
        # reach the delta refine pass instead of being short-circuited —
        # in either case the classifier is not asked to assess agreement.
        _reviewer_agreement_active = s.reviewer_agreement_gate_enabled and not (
            s.refine_delta_reuse_enabled and is_sendback_reentry(ctx.service, ticket.id)
        )

        if reviewer_comments and not _reviewer_agreement_active:
            # Delta-reuse sendback (or agreement gate disabled): every
            # verdict the classifier could produce is unusable here —
            # triage decisions are gated off by the sendback, dedup by
            # the operator-iteration guard, and the agreement
            # short-circuit is inactive.  Skip the LLM call and proceed
            # straight to the (delta) refine pass.
            return None

        # Gather standards context (best-effort).  The same conditions
        # gate the violation short-circuit below: a repo that opted out,
        # a user-authored draft, or a disabled gate must never be
        # standards-blocked, even if the classifier claims a violation.
        standards_ctx = ""
        repo_config = ctx.repo_config
        standards_gate_active = (
            s.standards_gate_enabled
            and repo_config is not None
            and repo_config.follows_robotsix_standards()
            and ticket.source != SourceKind.USER
            and bool(draft)
            and len(draft) >= 50
        )
        if standards_gate_active:
            standards_ctx = fetch_standards_context(s)

        # Operator-iteration guard: if a human has sent this ticket back
        # with "changes requested" feedback, they are actively shaping it —
        # do NOT let dedup auto-close it as a duplicate/already-done (that
        # discards their intent; see the auto-mail board-columns incident).
        from .helpers import OPERATOR_SENDBACK_PREFIX

        operator_iterating = False
        try:
            operator_iterating = any(
                ev.note and ev.note.startswith(OPERATOR_SENDBACK_PREFIX)
                for ev in ctx.service.history(ticket.id)  # type: ignore[attr-defined]
            )
        except Exception:
            log.debug("%s: dedup sendback-check skipped", ticket.id, exc_info=True)

        # Gather dedup candidates (reusing existing logic).
        candidates_json = ""
        if len(draft) >= 100 and not operator_iterating:
            try:
                from datetime import UTC, datetime

                from ...agents import dedup
                from ...core.datetime_utils import _as_utc
                from .helpers import _build_candidates_block

                all_tickets = ctx.service.list()
                now = datetime.now(UTC)
                lookback_cutoff = datetime.fromtimestamp(
                    now.timestamp() - s.dedup_lookback_days * 86400, tz=UTC
                )
                non_terminal = {State.CLOSED, State.ERRORED}
                candidates = [
                    t
                    for t in all_tickets
                    if t.id != ticket.id
                    and (
                        t.state not in non_terminal
                        or (
                            t.state == State.CLOSED
                            and _as_utc(t.updated_at) >= lookback_cutoff
                        )
                    )
                ]
                if ticket.parent_id is not None:
                    candidates = [
                        t
                        for t in candidates
                        if t.parent_id == ticket.parent_id
                        or t.id == ticket.parent_id
                        or t.parent_id is None
                        or t.state == State.CLOSED
                    ]
                from ...core.models import TicketKind

                candidates = [
                    t
                    for t in candidates
                    if t.kind != TicketKind.EPIC or t.id == ticket.parent_id
                ]
                candidates = dedup.rank_candidates_by_similarity(
                    draft_title=ticket.title,
                    draft_body=draft,
                    candidates=candidates,
                    max_candidates=s.dedup_max_candidates,
                )
                # Zero-overlap short-circuit (legacy dedup_skip_on_no_overlap):
                # when no candidate shares a meaningful token with the
                # draft, none can plausibly be a duplicate — leave the
                # candidates block empty so no dedup work reaches the LLM.
                if candidates and s.dedup_skip_on_no_overlap:
                    candidate_texts: list[str] = []
                    for t in candidates:
                        try:
                            body = ctx.service.workspace(t).read_description()
                        except Exception:
                            body = ""
                        candidate_texts.append(f"{t.title} {body}")
                    if not dedup.any_candidate_overlap(
                        draft_title=ticket.title,
                        draft_body=draft,
                        candidates_texts=candidate_texts,
                    ):
                        log.debug(
                            "%s: no candidate token overlap (%d candidates) — skipping dedup LLM call",
                            ticket.id,
                            len(candidates),
                        )
                        candidates = []
                if candidates:
                    candidates_json = _build_candidates_block(candidates, ctx)
            except Exception:
                log.debug(
                    "%s: dedup candidate gathering failed, proceeding without candidates",
                    ticket.id,
                    exc_info=True,
                )

        # Run the combined classifier.
        result = run_pre_refine_classifier(
            settings=s,
            title=title,
            draft=draft,
            standards_context=standards_ctx,
            candidates_json=candidates_json,
            reviewer_comments=reviewer_comments,
        )

        # --- Handle reviewer agreement (pre-refine short-circuit) ---
        if (
            reviewer_comments
            and result.reviewer_agreement is not None
            and _reviewer_agreement_active
        ):
            agreement = result.reviewer_agreement
            agreement_reason = result.reviewer_agreement_reason or ""
            short = agreement_reason[:400] + (
                "…" if len(agreement_reason) > 400 else ""
            )

            if agreement == "AGREE":
                # Reviewer confirms the draft's conclusion.
                from ...core.models import TicketKind

                if ticket.kind == TicketKind.TASK and not ticket.branch:
                    (ws.artifacts_dir / "draft-original.md").write_text(
                        draft if draft else "(title-only ticket, no body provided)",
                        encoding="utf-8",
                    )
                    _reconcile.write_file_map(ws, [], only_if_absent=True)
                    from . import _result_paths

                    return _result_paths.resolved_outcome(
                        ctx,
                        draft,
                        ticket.id,
                        f"reviewer agreement — routing to implement: {short}",
                        source=ticket.source,
                    )
                return Outcome(
                    State.DONE,
                    f"reviewer agreement — no change needed: {short}",
                )

            if agreement == "ADMIN_ONLY":
                (ws.artifacts_dir / "draft-original.md").write_text(
                    draft if draft else "(title-only ticket, no body provided)",
                    encoding="utf-8",
                )
                _reconcile.write_file_map(ws, [], only_if_absent=True)
                from . import _result_paths

                return _result_paths.resolved_outcome(
                    ctx,
                    draft,
                    ticket.id,
                    f"reviewer agreement — administrative feedback, routing to implement: {short}",
                    source=ticket.source,
                )
            # DISAGREE — fall through to the refine agent.

        # --- Handle standards violation ---
        if result.standards_violation and standards_gate_active:
            standard = result.standards_standard or "robotsix-standards"
            reason = result.standards_reason or "draft goal violates a fleet standard"
            if ci_lint_parity_restores_existing_check(repo_dir, draft, reason):
                log.info(
                    "%s: standards violation %r is a CI-lint parity false positive — "
                    "scripts/verify_tool_parity.py covers the tool; falling through",
                    ticket.id,
                    reason[:120],
                )
            else:
                log.info(
                    "%s: pre-refine classifier flagged standards violation of %s — %s",
                    ticket.id,
                    standard,
                    reason,
                )
                # Park in a human gate, not DONE: DONE is terminal and nothing
                # reopens it, so an over-strict verdict would silently discard
                # the ticket (2026-08/09 incident: a fix ticket rejected for not
                # restating a standard verbatim kept a board red for 11 days).
                # The board-gates-drain session approves, rewrites, or closes it
                # with a reason.  The STANDARDS_GATE_PREFIX note is unchanged so
                # existing dedup / external-fix phrase handling still matches.
                return Outcome(
                    State.HUMAN_ISSUE_APPROVAL,
                    f"{STANDARDS_GATE_PREFIX} draft conflicts with {standard} — {reason}",
                )

        # --- Handle dedup ---
        dup_id = None if operator_iterating else result.duplicate_of
        if dup_id:
            from ._gates_dedup import _dedup_close_protocol, _is_valid_dedup_target

            if _is_valid_dedup_target(ctx, ticket, dup_id, repo_dir, draft=draft):
                outcome = _dedup_close_protocol(
                    ctx, ticket, dup_id, result.dedup_reason, draft
                )
                if outcome is not None:
                    return outcome
                log.info(
                    "%s: pre-refine classifier named duplicate_of=%s but the "
                    "candidate could not be made actionable — keeping this "
                    "ticket open as the actionable owner",
                    ticket.id,
                    dup_id,
                )
            else:
                log.info(
                    "%s: pre-refine classifier named duplicate_of=%s but it is not a valid target — proceeding",
                    ticket.id,
                    dup_id,
                )
        done_id = None if operator_iterating else result.already_done
        if done_id:
            from ...core.dedup import _extract_paths
            from ._gates_dedup import _is_valid_dedup_target
            from .helpers import verify_claim

            reason_text = result.dedup_reason
            draft_paths = _extract_paths(draft)
            if (
                draft_paths
                and reason_text
                and not verify_claim(reason_text, draft_paths, repo_dir)
            ):
                log.info(
                    "%s: pre-refine classifier already_done claim (%s) could not be verified — proceeding",
                    ticket.id,
                    reason_text[:120],
                )
            elif _is_valid_dedup_target(ctx, ticket, done_id, repo_dir, draft=draft):
                return Outcome(
                    State.DONE,
                    f"{DEDUP_ALREADY_DONE_PREFIX}{done_id}: {reason_text}",
                )

        # --- Persist triage complexity for the refine agent, then
        # delegate the decision handling (NO_CHANGE / SKIP / MIGRATE
        # short-circuits, target validation, anti-bounce, and the
        # mechanical draft fast-path) to the shared legacy handler so
        # the collapsed classifier keeps the original semantics and
        # note formats. ---
        from ._triage import handle_triage_decision

        triage_verdict = TriageResult(
            decision=result.triage_decision,
            reason=result.triage_reason,
            target_board=result.target_board,
            complexity=result.complexity,
            trivial_scope=result.trivial_scope,
            exploration_findings=result.exploration_findings,
        )
        # Same gating as the legacy triage_skip: honor triage verdicts
        # (and the mechanical fast-path) only when triage is enabled and
        # there is no reviewer sendback — human-flagged changes always
        # take the full refine pass.
        if s.refine_triage_enabled and not reviewer_comments:
            outcome = handle_triage_decision(
                ctx, ticket, draft, repo_dir, ws, s, triage_verdict
            )
            if outcome is not None:
                return outcome
        # When triage is disabled or a reviewer sendback is in play the
        # legacy flow wrote no complexity artifact — leave any verdict
        # persisted by an earlier pass untouched.

        # REFINE — proceed to the refine agent.
        log.debug(
            "%s: pre-refine classifier REFINE — %s",
            ticket.id,
            result.triage_reason,
        )
        return None
