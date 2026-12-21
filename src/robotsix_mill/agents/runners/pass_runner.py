"""Shared agent-pass runner.

Extracts the common boilerplate shared by the periodic-pass runners
(audit, health, agent-check): read memory, invoke agent, write memory,
create draft tickets.
Agent modules are NOT imported here — the caller provides a callable.
"""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path, PurePath
from typing import Any

import yaml

from ...config import Settings
from ...core.dedup import (
    _extract_paths,
    annotate_child_body,
    find_inflight_overlap,
    find_open_ticket_overlaps,
)
from ...core.models import (
    SourceKind,
    Ticket,
    TicketKind,
)
from ...core.service import TicketService
from ...core.states import State
from ...core.text_utils import tail_keep
from ...core.workspace import Workspace
from ..validate_artifact_tool import validate_artifact_path
from . import module_size_findings

log = logging.getLogger("robotsix_mill.pass_runner")

# SourceKind values that represent automated scanner/finding agents.
# Drafts from these sources are grouped under rollup epics so the
# board shows one card per category instead of dozens of micro-tickets.
_SCANNER_SOURCES: frozenset[SourceKind] = frozenset(
    {
        SourceKind.AUDIT,
        SourceKind.SURVEY,
        SourceKind.AGENT,
        SourceKind.HEALTH,
        SourceKind.TEST_GAP,
        SourceKind.AGENT_CHECK,
        SourceKind.BC_CHECK,
        SourceKind.COMPLETENESS_CHECK,
        SourceKind.COPY_PASTE,
        SourceKind.FORGE_PARITY,
        SourceKind.TRACE_HEALTH,
        SourceKind.TRACE_REVIEW,
        SourceKind.MODULE_CURATOR,
        SourceKind.MODULE_SIZE,
        SourceKind.DOCSTRING_COVERAGE,
        SourceKind.MYPY_BASELINE,
        SourceKind.META,
        SourceKind.RUN_HEALTH,
        SourceKind.CONFIG_STANDARD,
    }
)

_ROLLUP_EPIC_TITLE_PREFIX = "Rollup: "

# Drafting stages gated by the pre-CREATE open-ticket overlap guard (gap:
# drafting-dedup-open-ticket-partial-overlap). Survey, meta and audit are
# the stages that file per-repo findings whose phrasing drifts across
# runs, so the gap-id / exact-title dedup and the post-refine duplicate
# stage miss partial overlaps with tickets already OPEN on the target
# repo (same target path or same posed decision). "fleet-compliance"
# findings are filed under SURVEY / AUDIT — there is no dedicated
# SourceKind for them.
_DRAFT_OVERLAP_GUARD_SOURCES: frozenset[SourceKind] = frozenset(
    {SourceKind.SURVEY, SourceKind.META, SourceKind.AUDIT}
)

# Free-form label stamped on survey/audit drafts that propose a new
# standing CI workflow, a new fleet-wide standard, or a new required
# check. These are workflow-policy changes — a genuine operator
# decision, never a routine auto-approvable code-quality follow-up — so
# they each land in ``human_issue_approval`` and cost a separate operator
# escalation panel. Tagging them makes the class discoverable so they can
# be batched into a single policy-review decision (the chat-drain agent
# recognises the tag; see docs/stages/approval-gate.md).
_POLICY_ADDITION_LABEL = "policy-addition"

# Substrings (matched case-insensitively against title + body) that
# identify a policy-addition. Two buckets: concrete tooling/gate names
# observed in the recurring escalations, and generic "add a standing
# gate / standardize X fleet-wide" phrasing. Kept deliberately narrow so
# ordinary code-quality drafts (a missing test, a refactor) are NOT
# mislabelled.
_POLICY_ADDITION_TOOLING_TERMS: tuple[str, ...] = (
    "ci workflow",
    "github actions workflow",
    "pre-commit hook",
    "pre-commit gate",
    "secret scanner",
    "secret scanning",
    "gitleaks",
    "trivy",
    "codeql",
    "openssf scorecard",
    "scorecard workflow",
    "visual regression",
    "chromatic",
    "radon",
    "xenon",
    "cyclomatic complexity",
    "complexity gate",
    "coverage gate",
    "code coverage measurement",
    "conventional commits",
    "prometheus metrics",
    "dependabot",
    "required status check",
    "required check",
    "quality gate",
    "guardrail policy",
)
_POLICY_ADDITION_STANDARD_TERMS: tuple[str, ...] = (
    "standardize",
    "fleet-wide standard",
    "fleet standard",
    "new ci gate",
    "add a ci gate",
    "add ci gate",
    "new standing gate",
    "new required gate",
)


def is_policy_addition(title: str, body: str) -> bool:
    """Return ``True`` when a draft proposes a *policy addition*.

    A policy addition introduces a standing CI workflow, a fleet-wide
    standard, or a new required check — a workflow-policy change that
    always needs an operator decision. Survey/audit file these
    repeatedly (complexity gates, secret scanners, Scorecard, coverage
    standardization, …); each lands in ``human_issue_approval`` and burns
    a separate escalation panel. Detecting the class lets the runner tag
    them (``_POLICY_ADDITION_LABEL``) so they can be batched for review.

    The check is a conservative keyword match over *title* + *body*; it
    only tags, never suppresses, so a false positive is cheap and a false
    negative just preserves today's per-ticket behaviour.
    """
    hay = f"{title}\n{body}".lower()
    return any(term in hay for term in _POLICY_ADDITION_TOOLING_TERMS) or any(
        term in hay for term in _POLICY_ADDITION_STANDARD_TERMS
    )


def _match_open_scanner_epic(
    tickets: list[Ticket], board_id: str, rollup_title: str
) -> str | None:
    """Return the id of the EPIC_OPEN rollup titled *rollup_title* on
    *board_id* among *tickets*, or ``None``.
    """
    for t in tickets:
        if (
            t.board_id == board_id
            and t.title == rollup_title
            and t.state == State.EPIC_OPEN
            and t.kind == TicketKind.EPIC
        ):
            return t.id
    return None


def _find_scanner_epic(
    service: TicketService, board_id: str, source_label: SourceKind
) -> str | None:
    """Find (never create) the open rollup epic for *source_label* on
    *board_id*; ``None`` when there is none.
    """
    return _match_open_scanner_epic(
        service.list(), board_id, f"{_ROLLUP_EPIC_TITLE_PREFIX}{source_label}"
    )


def _find_or_create_scanner_epic(
    service: TicketService,
    board_id: str,
    source_label: SourceKind,
    settings: Settings,
) -> str:
    """Find or create an EPIC_OPEN rollup for scanner findings from
    *source_label* on *board_id*.

    Returns the ticket ID of the rollup epic.  If an existing epic
    with the matching rollup title is found it is reused; otherwise a
    new epic is created.
    """
    rollup_title = f"{_ROLLUP_EPIC_TITLE_PREFIX}{source_label}"
    try:
        all_tickets = service.list()
    except Exception:
        log.debug(
            "_find_or_create_scanner_epic: service.list() failed — "
            "creating new epic (DB may not be initialised)"
        )
        # Create without checking — this is best-effort grouping.
        epic = service.create(
            title=rollup_title,
            description=(
                f"Rollup epic for {source_label} findings on {board_id}. "
                f"Individual findings are filed as children of this epic."
            ),
            source=source_label,
            kind=TicketKind.EPIC,
            board_id=board_id,
        )
        return epic.id

    existing = _match_open_scanner_epic(all_tickets, board_id, rollup_title)
    if existing is not None:
        return existing

    epic = service.create(
        title=rollup_title,
        description=(
            f"Rollup epic for {source_label} findings on {board_id}. "
            f"Individual findings are filed as children of this epic."
        ),
        source=source_label,
        kind=TicketKind.EPIC,
        board_id=board_id,
    )
    return epic.id


# Matches <!-- {label}-gap-id: foo_bar --> style markers in ticket descriptions.
# Label is a non-whitespace run with the optional `bespoke:<name>` shape that
# bespoke agents emit, plus `trace-health` / `trace-review` and any future
# SourceKind that writes a marker. The
# label-vs-source_kind comparison below filters the matches to the caller's
# scope; matching here is intentionally permissive to avoid silent drift as
# new SourceKinds are added (was a hardcoded alternation of 11 labels that
# left bespoke + 3 others silently unmatched).
_GAP_ID_RE = re.compile(r"<!--\s*(\S+)-gap-id:\s*(\S+)\s*-->")

# Sources whose drafts are rolled up into a single ticket per run when
# ``scanner_rollup`` is enabled. Deliberately narrower than
# ``_SCANNER_SOURCES`` above: that one decides which sources get an epic
# PARENT (grouping, #2672), this one decides which collapse N findings into
# ONE ticket (inflow throttling, #2667). The two landed as concurrent PRs and
# both named their set ``_SCANNER_SOURCES``, so the second silently shadowed
# the first — leaving epic parenting applied to 5 sources instead of 19.
# MODULE_SIZE is deliberately absent: each finding must be an addressable
# child ticket (see ``module_size_findings``), not a section of a summary.
_ROLLUP_SOURCES: frozenset[SourceKind] = frozenset(
    {
        SourceKind.DOCSTRING_COVERAGE,
        SourceKind.TEST_GAP,
        SourceKind.HEALTH,
        SourceKind.COMPLETENESS_CHECK,
    }
)


# Title-normalization patterns for same-board fingerprint dedup.
# Strips timestamps, file paths, and hex suffixes — two titles that
# describe the same symptom should produce the same fingerprint.
# A simplified copy of the _NORMALIZE_PATTERNS in
# runtime/routes/_tickets_ingest.py (kept local to avoid a
# runtime → agents/runners dependency inversion).
_TITLE_NORMALIZE_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(
            r"\b\d{8}T\d{6}Z-[a-z0-9]+(?:-[a-z0-9]+)*-[a-f0-9]{4}\b", re.IGNORECASE
        ),
        " ",
    ),
    (
        re.compile(
            r"\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:?\d{2})?)?\b",
            re.IGNORECASE,
        ),
        " ",
    ),
    (re.compile(r"\b\d{8}(?:T\d{6}Z)?\b", re.IGNORECASE), " "),
    (
        re.compile(
            r"""(?:\S+/)+   # one or more path segments ending with /
                     \S+\.\w+    # filename with extension
                     (?::\d+)?   # optional :line_number
                     """,
            re.VERBOSE,
        ),
        " ",
    ),
    (re.compile(r":\d+(?:-\d+)?"), " "),
    (re.compile(r"[-_][a-f0-9]{4,8}\b", re.IGNORECASE), " "),
]


def _normalize_title(title: str) -> str:
    """Produce a fingerprint of *title* for duplicate detection.

    Case-folds, strips timestamps, file paths, line references, and
    hex suffixes, then collapses whitespace.  Two titles that describe
    the same symptom should produce the same fingerprint.
    """
    normalized = title.casefold()
    for pattern, replacement in _TITLE_NORMALIZE_PATTERNS:
        normalized = pattern.sub(replacement, normalized)
    normalized = re.sub(r"\s+", " ", normalized).strip()
    normalized = normalized.strip(".,;:!?-–— \t")
    return normalized


def _title_fingerprint_match(
    target_service: TicketService,
    draft_title: str,
) -> str | None:
    """Return the ticket id of an existing open ticket on
    *target_service*'s board whose normalized title matches
    *draft_title*, or ``None``.

    Only considers tickets that are not in a terminal state
    (``CLOSED`` or ``ERRORED``).
    """
    draft_fp = _normalize_title(draft_title)
    if not draft_fp:
        return None
    try:
        all_tickets = target_service.list()
    except Exception:
        return None
    for t in all_tickets:
        if t.state in {State.CLOSED, State.ERRORED}:
            continue
        candidate_fp = _normalize_title(t.title)
        if candidate_fp and candidate_fp == draft_fp:
            return str(t.id) if t.id is not None else None
    return None


# Filler verbs agents prepend to gap ids ("add_…", "enforce_…") that carry no
# identity — dropped so ``enforce_dart_format_ci`` matches ``dart_format_ci``.
_GAP_ID_STOPWORDS: frozenset[str] = frozenset({"add", "enforce", "check"})


def canonical_gap_id(gap_id: str) -> str:
    """Return an order-insensitive dedup key for *gap_id*.

    Lowercases, splits on ``_`` / ``-``, drops filler stopwords, then sorts
    and re-joins the tokens, so ``ci_dart_format_gate`` and
    ``dart_format_ci_gate`` collapse to the same key. Falls back to the
    lowercased id when every token is a stopword.
    """
    raw = gap_id.strip().lower()
    tokens = [t for t in re.split(r"[_\-]+", raw) if t]
    kept = sorted(t for t in tokens if t not in _GAP_ID_STOPWORDS)
    return "_".join(kept) if kept else raw


def _find_prior_gap(
    verified: dict[str, dict[str, Any]], gap_id: str
) -> dict[str, Any] | None:
    """Look up *gap_id* in *verified*, exact first then by canonical key."""
    if gap_id in verified:
        return verified[gap_id]
    key = canonical_gap_id(gap_id)
    for prior_id, info in verified.items():
        if canonical_gap_id(prior_id) == key:
            return info
    return None


def _verify_prior_proposals(
    service: TicketService,
    settings: Settings,
    source_label: SourceKind,
) -> dict[str, Any][str, dict[str, Any]]:
    """Query the ticket store for drafts previously spawned by the
    agent identified by *source_label*, check their state, and return a
    mapping from ``gap_id`` → ``{ticket_id, state, resolution, branch}``.

    Only tickets whose description contains a ``<!-- {label}-gap-id:
    ... -->`` marker matching *source_label* are included.  Pre-rollout
    drafts without markers are silently skipped.
    """
    result: dict[str, Any][str, dict[str, Any]] = {}

    # 1. List all tickets; filter client-side to matching source.
    try:
        all_tickets = service.list()
    except Exception:
        log.debug(
            "_verify_prior_proposals: service.list() failed — "
            "returning empty mapping (DB may not be initialised)"
        )
        return result
    for ticket in all_tickets:
        if ticket.source != source_label:
            continue

        # A single stale / orphaned ticket whose board can no longer be
        # resolved (service.history -> _board_for raises ValueError) must
        # NOT abort the whole verification pass — skip it and continue.
        try:
            # 2. Read description and parse marker.
            desc = Workspace(
                settings.workspaces_dir_for(ticket.board_id), ticket.id
            ).read_description()
            for m in _GAP_ID_RE.finditer(desc):
                marker_label, gap_id = m.group(1), m.group(2)
                if marker_label != source_label:
                    continue

                # 3. Determine resolution.
                state_str = ticket.state.value
                if ticket.state == State.CLOSED:
                    history = service.history(ticket.id)
                    if any(ev.state == State.DONE for ev in history):
                        resolution = "merged"
                    else:
                        resolution = "declined"
                elif ticket.state == State.DONE:
                    resolution = "merged"
                else:
                    resolution = "in-flight"

                result[gap_id] = {
                    "ticket_id": ticket.id,
                    "state": state_str,
                    "resolution": resolution,
                    "branch": ticket.branch,
                }
        except Exception as exc:
            log.debug(
                "_verify_prior_proposals: skipping ticket %s — %s",
                ticket.id,
                exc,
            )
            continue

    return result


def _render_verified_summary(verified: dict[str, Any][str, dict[str, Any]]) -> str:
    """Render a one-line summary of prior proposals for agent input.

    The agent has ``read_ticket`` for on-demand lookup — no need to
    burn context on a full Markdown table every turn.
    """
    if not verified:
        return ""
    total = len(verified)
    open_count = sum(1 for v in verified.values() if v.get("resolution") == "in-flight")
    return (
        f"{total} prior proposal(s) on file; {open_count} still open. "
        f"Use `read_ticket` to fetch full details when needed."
    )


# The verified-state table (above) is injected fresh into the agent prompt every
# run as an EPHEMERAL block. When an agent copies it into its ``updated_memory``
# output it bakes per-ticket state (gap_id/ticket_id/state) into the cross-run
# ledger, which then accretes stale ticket rows forever. Memory is for
# cross-ticket patterns + things to monitor, not a per-ticket diary — ticket
# history lives in the DB. Strip the section on persist so the invariant holds
# regardless of whether the agent obeyed the prompt.
# Match ONLY the heading line + its blank lines + the contiguous Markdown table
# rows (``| … |``). Deliberately NOT ``.*?`` to the next heading — that would
# also swallow any prose the agent wrote AFTER the table when no later ``##``
# heading bounds it (observed wiping a whole ledger to empty). Stop at the first
# line that is neither blank nor a table row.
_EPHEMERAL_MEMORY_SECTION_RE = re.compile(
    r"(?m)^[ \t]*##\s*Prior proposals\b[^\n]*\n"  # heading line
    r"(?:[ \t]*\n)*"  # optional blank lines
    r"(?:[ \t]*\|[^\n]*\n?)+"  # one or more table rows (| … |)
)

# The ``<recent_proposals>…</recent_proposals>`` block is injected fresh into
# the agent prompt every run as transient DB-surfaced data (see
# ``_format_recent_proposals``). An agent that echoes that block into its
# ``updated_memory`` permanently contaminates the cross-run ledger — every
# subsequent run re-reads the phantom reference and treats it as real repo
# code. Strip any echoed block on persist. Non-greedy + DOTALL so it matches
# the full block across newlines, tolerant of surrounding whitespace.
_EPHEMERAL_RECENT_PROPOSALS_RE = re.compile(
    r"[ \t]*<recent_proposals>.*?</recent_proposals>[ \t]*\n?",
    re.DOTALL,
)


def strip_ephemeral_sections(memory_text: str) -> str:
    """Remove the DB-derived ``## Prior proposals — verified state`` table,
    plus any echoed ``<recent_proposals>…</recent_proposals>`` block, from a
    memory document before it is persisted to the cross-run ledger.

    Removes only the heading + the contiguous table rows (and the XML block) —
    any surrounding cross-ticket notes the agent wrote are preserved.
    """
    # Fast path: leave text byte-for-byte unchanged when there is nothing to
    # strip (the vast majority of memory documents) — only normalise whitespace
    # when a section is actually removed.
    if not memory_text or (
        "## Prior proposals" not in memory_text
        and "<recent_proposals>" not in memory_text
    ):
        return memory_text
    cleaned: str | None = None
    if "## Prior proposals" in memory_text:
        cleaned = _EPHEMERAL_MEMORY_SECTION_RE.sub("", memory_text)
    if "<recent_proposals>" in (cleaned if cleaned is not None else memory_text):
        cleaned = _EPHEMERAL_RECENT_PROPOSALS_RE.sub(
            "", cleaned if cleaned is not None else memory_text
        )
    # collapse the blank-line gap a removed section leaves behind. Use an
    # ``is not None`` guard (not ``or``) so a section that strips down to an
    # empty string isn't silently replaced by the original ``memory_text``.
    cleaned = re.sub(
        r"\n{3,}", "\n\n", cleaned if cleaned is not None else memory_text
    ).strip()
    return cleaned + "\n" if cleaned else ""


# Pattern for "Filed this run" / "filed this run" annotations in memory
# ledgers. Group 1 captures the gap_id before the dash/colon/space.
_FILED_ANNOTATION_RE = re.compile(
    r"(?:^|\n)\s*[-*]\s+(?P<gap_id>\S+)\s+[—–-]\s*[Ff]iled\b.*",
)


def _strip_unverified_filed_annotations(
    memory_text: str, verified_gap_ids: list[str]
) -> str:
    """Remove ``Filed this run`` / ``filed`` annotations from
    *memory_text* for gap IDs that are NOT in *verified_gap_ids*.

    An agent may write "gap-X — Filed this run" into its memory ledger
    for a gap that never made it into ``draft_titles``/``draft_bodies``/
    ``gap_ids`` (the structured-output contract).  On the next run the
    stale entry causes confusion and wasted budget.  This function
    strips those stale annotations before the memory is persisted,
    logging a warning for each removed line.

    Annotations whose gap ID IS in *verified_gap_ids* are left untouched.
    Lines that don't match the annotation pattern are left untouched.
    """
    if not memory_text:
        return memory_text

    verified_set = set(verified_gap_ids)
    lines = memory_text.split("\n")
    cleaned: list[str] = []
    stripped_count = 0

    for line in lines:
        m = _FILED_ANNOTATION_RE.match(line)
        if m:
            gap_id = m.group("gap_id")
            if gap_id not in verified_set:
                stripped_count += 1
                log.warning(
                    "stripping unverified 'Filed' annotation for gap %s "
                    "(not in verified_gap_ids: %s)",
                    gap_id,
                    verified_gap_ids,
                )
                continue
        cleaned.append(line)

    if stripped_count > 0:
        log.info(
            "stripped %d unverified 'Filed' annotation(s) from memory ledger",
            stripped_count,
        )
    return "\n".join(cleaned)


def _format_recent_proposals(tickets: list[Ticket], max_age_days: float = 7.0) -> str:
    """Format a ``<recent_proposals>`` block for agent prompt injection.

    One line per ticket: ``[STATE] id | title``, most recent first.
    Only tickets whose ``created_at`` is within *max_age_days* are
    included.  The full ``t.id`` is emitted so the agent can pass it
    straight to ``read_ticket`` (which rejects truncated IDs).
    """
    if max_age_days is not None and max_age_days > 0 and tickets:
        cutoff = datetime.now(UTC) - timedelta(days=max_age_days)
        tickets = [t for t in tickets if t.created_at and t.created_at >= cutoff]
    lines = ["<recent_proposals>", "[STATE] id | title"]
    if not tickets:
        lines.append("(no recent proposals)")
    else:
        for t in tickets:
            state_val = t.state.value
            lines.append(f"[{state_val}] {t.id} | {t.title}")
    lines.append("</recent_proposals>")
    return "\n".join(lines)


def load_memory(memory_file: Path, max_chars: int | None = None) -> str:
    """Read a memory ledger file; returns ``""`` if missing/unreadable.

    When *max_chars* is set and the file exceeds that limit, the oldest
    entries are dropped — only the last *max_chars* characters (most
    recent) are kept, adjusted to a newline boundary so entries aren't
    split mid-line.  A ``[... memory truncated: N chars omitted]`` note
    is prepended and a warning is logged.
    """
    try:
        if memory_file.exists():
            text = memory_file.read_text(encoding="utf-8")
            if max_chars is not None and len(text) > max_chars:
                original_size = len(text)
                text = tail_keep(text, max_chars, label="memory")
                log.warning(
                    "memory file %s truncated: %d → %d chars",
                    memory_file,
                    original_size,
                    len(text),
                )
            return text
    except OSError:
        log.warning("could not read memory file %s", memory_file)
    return ""


def persist_memory(memory_file: Path, text: str, max_chars: int | None = None) -> None:
    """Write *text* to *memory_file*, creating parent dirs as needed.

    Strips the ephemeral ``## Prior proposals — verified state`` table an
    agent may have copied back into its memory output — that block is
    injected fresh each run from the DB and must never accrete in the
    cross-run ledger.

    When *max_chars* is set and ``len(text) > max_chars``, the text is
    tail-truncated via :func:`tail_keep` before writing — the same
    primitive and label already used by :func:`load_memory`.  Ephemeral
    sections are stripped BEFORE the cap check so the budget isn't
    wasted on content that would be stripped anyway.
    """
    text = strip_ephemeral_sections(text)
    if max_chars is not None and len(text) > max_chars:
        original_size = len(text)
        text = tail_keep(text, max_chars, label="memory")
        log.warning(
            "memory file %s truncated on write: %d → %d chars",
            memory_file,
            original_size,
            len(text),
        )
    if text or not memory_file.exists():
        try:
            memory_file.parent.mkdir(parents=True, exist_ok=True)
            memory_file.write_text(text, encoding="utf-8")
        except OSError:
            log.warning("could not write memory file %s", memory_file)


@dataclass
class AgentPassResult:
    """Internal result of running an agent pass."""

    updated_memory: str
    drafts_created: list[dict[str, Any]]  # [{"id": ..., "title": ...}, ...]
    session_id: str = ""
    # The agent's one-line account of what it examined + the basis for the
    # number of drafts it filed. Surfaced as the run-registry summary so an
    # operator can tell a legitimate 0-draft run from a no-op.
    summary: str = ""


def _test_file_exists_for_gap(repo_dir: Path, title: str) -> bool:
    """Return ``True`` if the expected test file(s) for a draft
    already exist on disk.

    For **test-gap** drafts, parses titles of the form
    ``test gap: add unit tests for <module_path>`` and derives the
    expected test-file path under ``repo_dir / "tests"``.

    For **health** drafts, parses titles of the form
    ``Add tests/<dir>/ test subdirectory for ...`` and checks whether
    any ``test_*.py`` file already exists under that test directory.

    Returns ``False`` (conservative: don't block) on any parse failure.
    """
    # TEST_GAP pattern: "test gap: add unit tests for <module_path>"
    m = re.match(r"^test gap: add unit tests for (.+)", title)
    if m:
        module_path = m.group(1).strip()

        # Strip leading src/robotsix_mill/ prefix if present (the system
        # prompt example uses the short form, but guard against the LLM
        # emitting the full path).
        prefix = "src/robotsix_mill/"
        module_path = module_path.removeprefix(prefix)

        # Must end with .py to derive a test file.
        if not module_path.endswith(".py"):
            return False

        # Split into directory and basename: foo.py → test_foo.py
        parts = module_path.rsplit("/", 1)
        if len(parts) == 2:
            directory, basename = parts
            test_path = repo_dir / "tests" / directory / f"test_{basename}"
        else:
            basename = module_path
            test_path = repo_dir / "tests" / f"test_{basename}"

        # Primary check: the strict naming-convention mirror.
        if test_path.exists():
            return True

        # Narrowly-scoped fallback for route modules under
        # ``runtime/routes/``: those are exercised through the FastAPI app
        # via HTTP-endpoint tests, not via a 1:1 mirror file (e.g.
        # ``runtime/routes/_candidates.py`` is tested in
        # ``tests/runtime/test_candidates_routes.py``). Confined to this
        # prefix so non-route modules retain strict-mirror semantics.
        if module_path.startswith("runtime/routes/"):
            # basename without .py, leading underscores stripped:
            # _candidates.py -> candidates, _health.py -> health.
            token = basename[: -len(".py")].lstrip("_")
            if token:
                runtime_tests = repo_dir / "tests" / "runtime"
                for test_file in runtime_tests.rglob("test_*.py"):
                    if token in test_file.name:
                        return True
                    try:
                        contents = test_file.read_text(encoding="utf-8")
                    except OSError:
                        # Unreadable file — skip it, never raise out of the guard.
                        continue
                    if f"/{token}" in contents or f"test_{token}" in contents:
                        return True

        return False

    # HEALTH pattern: "Add tests/<dir>/ test subdirectory for ..."
    m = re.match(r"^Add tests/(.+?)/", title)
    if m:
        test_dir = repo_dir / "tests" / m.group(1).strip()
        if test_dir.is_dir():
            return any(test_dir.glob("test_*.py"))
        return False

    return False


def _source_module_exists_for_gap(repo_dir: Path, title: str) -> bool:
    """Return ``True`` when the **source** module a test-gap draft names
    actually exists in the audited repo's cloned tree.

    This is the inverse of ``_test_file_exists_for_gap``: that helper
    suppresses a draft when the expected *test* file already exists, while
    this one suppresses a draft when the *source* module is **absent** from
    the cloned tree — a cross-repo misrouting guard. The test-gap detector
    occasionally hallucinates module paths from its own knowledge of the mill
    codebase rather than strictly from the audited tree, filing
    ``test gap: add unit tests for <module>`` drafts for modules that exist
    only in another repository.

    Parses titles of the form ``test gap: add unit tests for <module_path>``
    with the same regex as ``_test_file_exists_for_gap``. Returns ``True``
    (conservative: do **not** suppress) on any parse failure — i.e. when the
    title does not match the test-gap pattern, or ``<module_path>`` does not
    end in ``.py``. The module is resolved flexibly against *repo_dir*,
    returning ``True`` if any candidate location is an existing file:

    * ``repo_dir / module_path`` (path already relative to the repo root,
      possibly already including a ``src/<pkg>/`` prefix).
    * ``repo_dir / "src" / <pkg> / module_path`` for each immediate
      subdirectory ``<pkg>`` of ``repo_dir / "src"`` (handles the common case
      where the agent emits the path relative to the package source root,
      e.g. ``stages/refine/orchestration.py`` →
      ``src/robotsix_mill/stages/refine/orchestration.py``).

    Returns ``False`` only when the module resolves to none of the candidate
    locations.
    """
    m = re.match(r"^test gap: add unit tests for (.+)", title)
    if not m:
        return True

    module_path = m.group(1).strip()
    # Strip a trailing :NN / :NN-NN line-range suffix if present.
    module_path = re.sub(r":\d+(?:-\d+)?$", "", module_path).strip()

    # Must end with .py to name a source module — otherwise pass through.
    if not module_path.endswith(".py"):
        return True

    # Candidate 1: path already relative to the repo root (possibly already
    # including a src/<pkg>/ prefix).
    if (repo_dir / module_path).is_file():
        return True

    # Candidate 2: path relative to a package source root under src/.
    src_dir = repo_dir / "src"
    if src_dir.is_dir():
        for pkg in src_dir.iterdir():
            if pkg.is_dir() and (pkg / module_path).is_file():
                return True

    return False


# --- module_curator premise check: move-destination classification -------
#
# Reorg / consolidate drafts frame the proposed layout as a mechanical
# move (`git mv <src> <dest>`, or an `old -> new` arrow), so the
# DESTINATION paths are expected to be absent on HEAD — flagging them as
# "no longer exists on HEAD" is a deterministic false positive. The path
# token shapes mirror `_PATH_TOKEN_RE` in dedup.py; over-matching here is
# harmless because a destination only matters when it is also one of the
# paths the draft's source check inspects.
_GIT_MV_RE = re.compile(
    r"\bgit mv\s+"
    r"([\w.+-]+(?:/[\w.+-]+)*\.[A-Za-z][A-Za-z0-9]{0,6})"
    r"\s+"
    r"([\w.+-]+(?:/[\w.+-]+)*\.[A-Za-z][A-Za-z0-9]{0,6})\b",
    re.IGNORECASE,
)
_ARROW_MOVE_RE = re.compile(
    r"([\w.+-]+(?:/[\w.+-]+)*\.[A-Za-z][A-Za-z0-9]{0,6})"
    r"\s*(?:->|=>|→)\s*"
    r"([\w.+-]+(?:/[\w.+-]+)*\.[A-Za-z][A-Za-z0-9]{0,6})\b"
)
# Prose markers that frame the adjacent paths as "expected to be absent".
_DESTINATION_MARKER_RE = re.compile(
    r"(?:proposed|destination|expected to be absent|to be created|will be created|new directory)",
    re.IGNORECASE,
)


def _extract_move_destinations(text: str) -> set[str]:
    """Return path tokens the draft itself frames as move destinations.

    These paths are expected to be absent on HEAD (the target of a
    ``git mv``), so the stale-path advisory must never flag them.
    """
    destinations: set[str] = set()
    # Lines whose moves are captured precisely by the git mv / arrow
    # regexes. Their marker-based fallback is skipped so the SOURCE token
    # on the same line is never mis-classified as a destination.
    precise_lines: set[int] = set()

    for m in _GIT_MV_RE.finditer(text):
        destinations.add(m.group(2))
        precise_lines.add(text.count("\n", 0, m.start()))
    for m in _ARROW_MOVE_RE.finditer(text):
        destinations.add(m.group(2))
        precise_lines.add(text.count("\n", 0, m.start()))
    for lineno, line in enumerate(text.splitlines()):
        if lineno in precise_lines:
            continue
        if _DESTINATION_MARKER_RE.search(line):
            destinations.update(_extract_paths(line))
    return destinations


def _resolve_artifact_path(repo_dir: Path, rel_path: str) -> str:
    """Resolve *rel_path* to a real relative path inside *repo_dir*.

    A bare basename (no ``/``) — e.g. ``test_x.py`` cited for
    ``tests/.../test_x.py`` — is resolved against the live tree so the
    premise check validates the actual file rather than a non-existent
    repo-root sibling. Returns *rel_path* unchanged when no file with
    that basename exists (the caller's existence check then reports it
    MISSING) or when the basename is ambiguous.
    """
    if "/" in rel_path:
        return rel_path
    root = Path(repo_dir).resolve()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in (".git", "__pycache__")]
        if rel_path in filenames:
            try:
                return str((Path(dirpath) / rel_path).relative_to(root))
            except ValueError:
                return rel_path
    return rel_path


def _is_module_meta_path(rel_path: str) -> bool:
    """True when *rel_path* is the module registry itself (or its bare
    basename). The module-curator registry file legitimately lives under
    a module's paths (``init``), so a draft that merely *mentions*
    ``docs/modules.yaml`` must never be misread as an unclassified target
    (the 14ab false-positive shape).
    """
    return rel_path in ("docs/modules.yaml", "modules.yaml")


def _path_is_referenced_on_head(repo_dir: Path, rel_path: str) -> bool:
    """True when any tracked reference scope in the checkout mentions
    *rel_path*.

    Searches the same scope as a docs-stale-reference sweep: every file
    under ``docs/**`` (which includes ``docs/modules.yaml``), the
    ``mkdocs.yml`` / ``mkdocs.yaml`` nav, and ``README*`` / ``CHANGELOG*``
    at the repo root. *repo_dir* is a fresh checkout, so the files on disk
    are exactly the files tracked on HEAD — walking these scopes is
    equivalent to ``git grep`` against the filed tree at premise-check
    time.

    The existence check (``(repo_dir / path).exists()``) decides *whether*
    a cited path is gone; this decides *whether anything still notices* it
    is gone. A stale-path advisory is only attached when both hold: a path
    that is absent AND unreferenced cannot have its "missing" premise
    independently confirmed at filing time, and flagging it only misleads
    the implement agent.
    """
    needle = rel_path

    def _mentions(path: Path) -> bool:
        try:
            return needle in path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return False

    docs_dir = repo_dir / "docs"
    if docs_dir.is_dir():
        for dirpath, dirnames, filenames in os.walk(docs_dir):
            dirnames[:] = [d for d in dirnames if d not in (".git", "__pycache__")]
            if any(_mentions(Path(dirpath) / f) for f in filenames):
                return True
    try:
        for entry in repo_dir.iterdir():
            if not entry.is_file():
                continue
            if (
                entry.name.startswith("README")
                or entry.name.startswith("CHANGELOG")
                or entry.name in ("mkdocs.yml", "mkdocs.yaml")
            ):
                if _mentions(entry):
                    return True
    except OSError:
        return False
    return False


def _module_curator_premise_check(
    repo_dir: Path, title: str, body: str
) -> tuple[str, str] | None:
    """Verify a module_curator draft's factual premise against the
    cloned tree. Returns None when the premise holds (file the draft as-is),
    or a (disposition, note) tuple where disposition is 'suppress' or
    'advisory'. Conservative: returns None on any parse ambiguity so
    legitimate drafts are never blocked.

    ``(repo_dir / rel_path).exists()`` IS the HEAD check: ``repo_dir`` is a
    fresh checkout of ``settings.forge_target_branch``.

    The stale-path advisory only inspects claimed-SOURCE paths: paths the
    draft itself frames as move destinations (``git mv`` / ``old -> new``
    / "Proposed" / "expected to be absent") are expected to be absent and
    are never flagged, and bare filenames are resolved against the whole
    tree before flagging. A missing path is flagged ONLY when a tracked
    reference scope (docs/**, mkdocs.yml nav, docs/modules.yaml, README*,
    CHANGELOG) still mentions it — an absent AND unreferenced path cannot
    have its "missing" premise independently confirmed at filing time, so
    the advisory is downgraded to an internal note and the draft files
    as-is.
    """
    paths = _extract_paths(f"{title}\n{body}")
    title_lower = title.lower()
    body_lower = body.lower()

    # 1. suppress — a file-missing assertion that is in fact false.
    missing_signal = (
        re.match(r"^\s*create\s+\S", title_lower) is not None
        or "missing" in title_lower
        or "does not exist" in title_lower
        or "is absent" in title_lower
        or "missing" in body_lower
        or "does not exist" in body_lower
    )
    if missing_signal:
        for path in paths:
            if (repo_dir / path).exists():
                return ("suppress", f"{path} already exists on HEAD")

    # 2. advisory — a stale classify/relocate premise.
    classify_shape = (
        re.match(r"^\s*classify\s+", title_lower) is not None
        or re.match(r"^\s*reorganize module\s+", title_lower) is not None
        or re.match(r"^\s*consolidate modules?\s+", title_lower) is not None
        or re.match(r"^\s*cleanup module\s+", title_lower) is not None
    )
    if classify_shape:
        destinations = _extract_move_destinations(f"{title}\n{body}")
        for path in paths:
            # Move destinations are expected to be absent on HEAD — never
            # flag them as stale. The existence check runs only against
            # the draft's claimed-SOURCE paths.
            if path in destinations:
                continue
            # Resolve a bare basename to its real tracked path before the
            # existence check — a repo-root sibling never exists, so an
            # unresolved basename would read as MISSING even when the file
            # is present (the e99b false-positive shape). Existence is
            # confirmed against the live checkout via validate_artifact.
            target = _resolve_artifact_path(repo_dir, path)
            existence = validate_artifact_path(repo_dir, target)
            if existence.startswith("MISSING"):
                # Advisory only when the path's disappearance is REAL and
                # something still references it — an absent AND
                # unreferenced path is a premise the implement agent
                # would otherwise have to disprove by hand.
                if _path_is_referenced_on_head(repo_dir, path):
                    return (
                        "advisory",
                        (
                            f"path {path} no longer exists on HEAD "
                            f"(validate_artifact: {existence})"
                        ),
                    )
                log.info(
                    "module_curator: '%s' no longer exists on HEAD and is "
                    "unreferenced — downgrading stale-path advisory to an "
                    "internal note (draft files as-is)",
                    path,
                )
        # Already classified under an existing module's paths glob?
        try:
            modules_file = repo_dir / "docs" / "modules.yaml"
            if modules_file.exists():
                data = yaml.safe_load(modules_file.read_text(encoding="utf-8"))
                modules = data.get("modules", []) if isinstance(data, dict) else []
                for path in paths:
                    if path in destinations:
                        continue
                    # The registry file itself (or its bare basename)
                    # legitimately lives under a module's paths — never
                    # treat it as an unclassified target (the 14ab
                    # false-positive shape).
                    if _is_module_meta_path(path):
                        continue
                    # A claimed-but-missing path is a stale-path concern,
                    # not an unclassified duplicate — stay silent.
                    target = _resolve_artifact_path(repo_dir, path)
                    if validate_artifact_path(repo_dir, target).startswith("MISSING"):
                        continue
                    for mod in modules:
                        mod_id = mod.get("id", "")
                        for glob in mod.get("paths", []) or []:
                            if PurePath(path).match(glob) or path in glob:
                                return (
                                    "advisory",
                                    (
                                        f"{path} is already classified under module "
                                        f"{mod_id} in docs/modules.yaml "
                                        f"(matching paths glob: {glob}; "
                                        f"exists on HEAD)"
                                    ),
                                )
        except Exception:
            return None

    return None


def _resolve_board_id(settings: Any, repo_id: str) -> str:
    """Resolve a board_id for *repo_id* from the repos registry.

    Returns the board_id string, or raises ``ValueError`` when *repo_id*
    is not found in the registry.
    """
    from ...config import get_repos_config

    repos = get_repos_config()
    repo_config = repos.repos.get(repo_id)
    if repo_config is None:
        raise ValueError(
            f"Unknown repo_id {repo_id!r} — cannot resolve board for "
            f"cross-board ticket filing. Registered repos: "
            f"{sorted(repos.repos.keys())}"
        )
    return repo_config.board_id


def _verify_prior_on_board(
    settings: Any,
    board_id: str,
    source_label: SourceKind,
) -> dict[str, Any][str, dict[str, Any]]:
    """Verify prior proposals on an arbitrary *board_id*.

    Identical to :func:`_verify_prior_proposals` but scoped to a
    specific board rather than the default service's board.  Used for
    cross-board dedup when a periodic pass files a draft on a board
    other than the current repo's (e.g. survey filing on the standards
    board).
    """
    target_service = TicketService(settings, board_id=board_id)
    return _verify_prior_proposals(target_service, settings, source_label)


def _maybe_collapse_scanner_rollup(
    res: Any,
    source_label: SourceKind,
    gap_ids: list[str],
    limit: int,
    settings: Settings,
    max_drafts: int | None = None,
) -> tuple[list[str], int]:
    """Collapse scanner findings into a single rollup ticket when enabled.

    When *settings.scanner_rollup* is enabled, the source is in
    *_ROLLUP_SOURCES*, and there are ≥ 2 drafts, all findings are
    collapsed into a single rollup ticket.  Also applies the per-source
    cap when rollup is off and no explicit *max_drafts* was set.

    Returns possibly-modified (*gap_ids*, *limit*).
    """
    if settings.scanner_rollup and source_label in _ROLLUP_SOURCES and limit >= 2:
        from datetime import date as _date

        sections: list[str] = []
        all_gap_ids: list[str] = []
        for i in range(limit):
            title = res.draft_titles[i]
            body = res.draft_bodies[i]
            sections.append(f"## {i + 1}. {title}\n\n{body}")
            if i < len(gap_ids) and gap_ids[i]:
                all_gap_ids.append(gap_ids[i])
        rollup_title = (
            f"{source_label} scan: {limit} findings ({_date.today().isoformat()})"
        )
        rollup_body = "\n\n".join(sections)
        # Replace the multi-draft lists with a single rollup entry.
        res.draft_titles = [rollup_title]
        res.draft_bodies = [rollup_body]
        gap_ids = ["_".join(all_gap_ids)] if all_gap_ids else []
        limit = 1
    elif source_label in _ROLLUP_SOURCES and max_drafts is None:
        # Apply per-source cap for scanner sources when rollup is off
        # and no explicit max_drafts was set by the caller.
        limit = min(limit, settings.scanner_max_drafts_per_run)

    return gap_ids, limit


_OBSERVED_ON_RE = re.compile(r"^Observed on:\s*(\S+)\s*$", re.MULTILINE)


def _add_observed_on_evidence(
    target_service: TicketService,
    settings: Settings,
    ticket_id: str,
    body: str,
    source_label: SourceKind,
) -> None:
    """Record new ``Observed on: <repo>`` evidence on an existing ticket.

    A pattern seen on several repos dedups (by gap-id) onto one owner-board
    ticket; each additional repo is appended as a comment so the ticket
    keeps every scanned repo as evidence. Best-effort.
    """
    repos = _OBSERVED_ON_RE.findall(body)
    if not repos:
        return
    try:
        texts = [
            Workspace(
                settings.workspaces_dir_for(target_service.board_id), ticket_id
            ).read_description()
        ]
        comments: list[Any] = list(target_service.list_comments(ticket_id) or [])
        texts.extend(c.body for c in comments)
        known = set(_OBSERVED_ON_RE.findall("\n".join(texts)))
        for repo in repos:
            if repo in known:
                continue
            known.add(repo)
            target_service.add_comment(
                ticket_id, f"Observed on: {repo}", author=str(source_label)
            )
    except Exception:
        log.exception(
            "%s: failed to record observed-on evidence on %s", source_label, ticket_id
        )


def _create_one_draft(
    i: int,
    res: Any,
    gap_ids: list[str],
    draft_target_repo_ids: list[str],
    source_label: SourceKind,
    service: TicketService,
    settings: Settings,
    origin_session: str | None,
    repo_dir: Path | None,
) -> tuple[dict[str, str] | None, str]:
    """Create a single draft ticket from the agent's output at index *i*.

    Handles target-board resolution, cross-board dedup, live-filesystem
    guards (test-file-exists, source-module-exists), module-curator
    premise checks, scanner rollup epic resolution, and the final
    ``TicketService.create`` call.

    Returns ``(ticket_info, verified_gap_id)`` where *ticket_info* is
    ``{"id": …, "title": …}`` on success and ``None`` when the draft is
    skipped (suppressed, deduped, or creation fails).  *verified_gap_id*
    is the ``gap_id`` that was actually filed (empty string when none).
    """
    title = res.draft_titles[i]
    body = res.draft_bodies[i]
    if not title or not body:
        return None, ""

    gap_id = gap_ids[i] if i < len(gap_ids) and gap_ids[i] else ""

    # --- Resolve the target board for this draft. ---
    target_repo_id = (
        draft_target_repo_ids[i]
        if i < len(draft_target_repo_ids) and draft_target_repo_ids[i]
        else ""
    )
    if target_repo_id:
        try:
            target_board_id = _resolve_board_id(settings, target_repo_id)
        except ValueError as exc:
            log.warning(
                "%s draft %d skipped — cannot resolve target repo %r: %s",
                source_label,
                i,
                target_repo_id,
                exc,
            )
            return None, ""
        target_service = TicketService(settings, board_id=target_board_id)
    else:
        target_board_id = service.board_id
        target_service = service

    # --- Dedup: check the target board for prior proposals ---
    # Gap-id check (was previously only in the cross-board branch —
    # now runs unconditionally for same-board drafts too).  Prevents
    # re-filing the same finding on every run when the draft lands on
    # the pass's own board.
    target_verified = _verify_prior_on_board(settings, target_board_id, source_label)
    # Canonical (token-order-insensitive) match: ``ci_dart_format_gate`` and
    # ``dart_format_ci_gate`` name the same finding.
    prior = _find_prior_gap(target_verified, gap_id) if gap_id else None
    if prior is not None:
        log.info(
            "%s draft %d skipped — gap_id %r already exists on target board %s "
            "(ticket %s, state %s)",
            source_label,
            i,
            gap_id,
            target_board_id,
            prior["ticket_id"],
            prior["state"],
        )
        _add_observed_on_evidence(
            target_service,
            settings,
            prior["ticket_id"],
            body,
            source_label,
        )
        return None, ""

    # Fallback: when there is no gap_id, apply normalized-title
    # fingerprint matching against open tickets on the target board
    # before calling create — identical titles collapse onto the
    # existing ticket with a history note instead of a new card.
    if not gap_id:
        dup_id = _title_fingerprint_match(target_service, title)
        if dup_id is not None:
            target_service.add_history_note(
                dup_id,
                f"re-reported by {source_label} on {date.today().isoformat()} "
                "(fingerprint match)",
            )
            log.info(
                "%s draft %d skipped — title fingerprint match on target board %s "
                "(ticket %s)",
                source_label,
                i,
                target_board_id,
                dup_id,
            )
            return None, ""

    # Pre-CREATE partial-overlap guard (drafting stages only): when an
    # OPEN ticket on the target board already covers this draft's target
    # path (e.g. ``.github/workflows/ci.yml``, ``Dockerfile``) or a
    # decision keyword (digest-pin, job_split, required contexts,
    # reusable migration), suppress the draft — filing it would run the
    # full pipeline in parallel and re-ask a decision an open ticket
    # already poses (or is blocked on).
    if source_label in _DRAFT_OVERLAP_GUARD_SOURCES:
        overlaps = find_open_ticket_overlaps(
            target_service,
            target_board_id,
            settings,
            title,
            body,
        )
        if overlaps:
            covered = overlaps[0]
            log.info(
                "%s draft %d suppressed — open ticket %s on board %s already "
                "covers target path/decision: %s",
                source_label,
                i,
                covered.id,
                target_board_id,
                title,
            )
            try:
                target_service.add_history_note(
                    covered.id,
                    f"overlapping draft suppressed by {source_label} on "
                    f"{date.today().isoformat()} (target path/decision overlap)",
                )
            except Exception:
                log.warning(
                    "%s: failed to record suppression note on %s",
                    source_label,
                    covered.id,
                )
            # Keep the scanned repo's evidence on the covering ticket so the
            # open ticket remains the single source (mirrors the gap-id
            # dedup branch).
            _add_observed_on_evidence(
                target_service,
                settings,
                covered.id,
                body,
                source_label,
            )
            return None, ""

    # Live-filesystem guard: skip drafts whose expected test
    # file(s) already exist on disk.
    if (
        source_label in (SourceKind.TEST_GAP, SourceKind.HEALTH)
        and repo_dir is not None
    ) and _test_file_exists_for_gap(repo_dir, title):
        log.warning(
            "%s draft skipped — test file(s) already exist on disk: %s",
            source_label,
            title,
        )
        return None, ""
    # Source-module-existence guard: skip a TEST_GAP draft whose source
    # module is absent from the audited tree (inverse of the test-file
    # check above — a cross-repo misrouting guard). HEALTH drafts target a
    # tests/<dir>/ subdirectory, not a single source module, so they are
    # deliberately excluded.
    if source_label == SourceKind.TEST_GAP and repo_dir is not None:
        if not _source_module_exists_for_gap(repo_dir, title):
            log.warning(
                "%s draft suppressed — source module absent from audited tree: %s",
                source_label,
                title,
            )
            return None, ""
    # Module-curator premise guard: verify the draft's factual claim
    # against the cloned tree before filing. An unambiguous file-exists
    # falsification suppresses the draft; every other stale/overlap
    # signal annotates (never silently drops).
    if source_label == SourceKind.MODULE_CURATOR and repo_dir is not None:
        verdict = _module_curator_premise_check(repo_dir, title, body)
        if verdict is not None:
            disposition, note = verdict
            if disposition == "suppress":
                log.warning(
                    "%s draft suppressed — false premise (%s): %s",
                    source_label,
                    note,
                    title,
                )
                return None, ""
            # advisory: annotate, never drop
            body = annotate_child_body(
                body,
                note,
                source_desc="module_curator pre-filing premise check",
            )
        # In-flight sibling cross-reference (advisory, best-effort).
        try:
            overlap = find_inflight_overlap(
                service,
                "",
                title,
                body,
                settings,
                datetime.now(UTC),
            )
            if overlap is not None:
                body = annotate_child_body(
                    body,
                    overlap,
                    source_desc="module_curator pre-filing dedup",
                )
        except Exception:
            log.exception(
                "%s: in-flight sibling cross-reference failed: %s",
                source_label,
                title,
            )
    # Append gap-id marker if available.
    if gap_id:
        body += f"\n\n<!-- {source_label}-gap-id: {gap_id} -->"

    # Resolve parent epic for scanner sources — group findings
    # under one rollup epic per (source, board) so the board shows
    # one card per category instead of dozens of micro-tickets.
    # The epic is created only here, right before its first child; if
    # that child then fails to file, a freshly-created epic is deleted
    # so no empty rollup card is left on the board.
    parent_id: str | None = None
    created_epic = False
    if source_label in _SCANNER_SOURCES:
        try:
            parent_id = _find_scanner_epic(
                target_service, target_board_id, source_label
            )
        except Exception:
            parent_id = None
        try:
            if parent_id is None:
                parent_id = _find_or_create_scanner_epic(
                    target_service, target_board_id, source_label, settings
                )
                created_epic = True
        except Exception:
            log.exception(
                "%s: failed to find/create scanner rollup epic for board %s",
                source_label,
                target_board_id,
            )
            # Best-effort: proceed without parent grouping.

    try:
        ticket = target_service.create(
            title,
            body,
            source=source_label,
            origin_session=origin_session,
            board_id=target_board_id,
            parent_id=parent_id,
        )
        log.info(
            "%s spawned draft %s on board %s: %s",
            source_label,
            ticket.id,
            target_board_id,
            title,
        )
        # Tag survey/audit CI-tooling / fleet-standard proposals so the
        # policy-addition class is discoverable and can be batched into a
        # single policy-review decision instead of one escalation panel
        # each (see docs/stages/approval-gate.md). Best-effort — a label
        # failure must never abort draft creation.
        if source_label in (
            SourceKind.AUDIT,
            SourceKind.SURVEY,
        ) and is_policy_addition(title, body):
            try:
                target_service.set_labels(ticket.id, [_POLICY_ADDITION_LABEL])
            except Exception:
                log.exception(
                    "%s: failed to apply %s label to draft %s",
                    source_label,
                    _POLICY_ADDITION_LABEL,
                    ticket.id,
                )
        return {"id": ticket.id, "title": ticket.title}, gap_id
    except Exception:
        log.exception("failed to create draft ticket: %s", title)
        if created_epic and parent_id is not None:
            try:
                if not any(t.parent_id == parent_id for t in target_service.list()):
                    target_service.delete(parent_id)
            except Exception:
                log.exception(
                    "%s: failed to delete empty rollup epic %s",
                    source_label,
                    parent_id,
                )
        return None, ""


def _post_module_size_report(
    service: TicketService,
    settings: Settings,
    res: Any,
    limit: int,
    created: list[dict[str, str]],
) -> None:
    """Post the full untruncated module_size report on the rollup epic.

    *limit* is the total finding count, NOT the per-run draft cap —
    findings above the cap still appear (marked "no child filed").
    The epic is only looked up, never created here: it is created
    lazily when the first child draft is filed, so a pass that files
    nothing must not leave an empty rollup card on the board.
    Best-effort: a comment failure must never abort the pass.
    """
    try:
        epic_id = _find_scanner_epic(service, service.board_id, SourceKind.MODULE_SIZE)
        if epic_id is None:
            log.info(
                "module_size: no rollup epic on board %s (no child filed) "
                "— skipping scan report",
                service.board_id,
            )
            return
        report = module_size_findings.render_report(
            res.draft_titles[:limit], res.draft_bodies[:limit], created
        )
        service.add_comment(epic_id, report, author="module_size")
    except Exception:
        log.exception("module_size: failed to post scan report on rollup epic")


def run_agent_pass(
    agent_fn: Callable[..., Any],
    *,
    memory_file: Path,
    source_label: SourceKind,
    service: TicketService,
    settings: Settings,
    origin_session: str | None = None,
    max_drafts: int | None = None,
    repo_dir: Path | None = None,
) -> AgentPassResult:
    """Execute one agent pass with shared boilerplate.

    Args:
        agent_fn: Callable invoked as ``agent_fn(settings=settings,
                  memory=memory_text)``.  The caller pre-bakes extra
                  kwargs (e.g. ``repo_dir``) via ``functools.partial``.
        memory_file: Path to the memory/ledger file.
        source_label: Label for draft ticket ``source`` field (e.g.
                      ``SourceKind.AUDIT``, ``SourceKind.AGENT``).
        service: ``TicketService`` for creating draft tickets.
        settings: Mill settings (passed through to the agent callable).
        origin_session: Value for ``origin_session`` on created tickets.
        max_drafts: If set, limit the number of draft tickets created
                    (clips ``draft_titles``, ``draft_bodies``, and
                    ``gap_ids`` before the creation loop).  Defaults to
                    ``None`` (no limit).
        repo_dir: Path to the cloned repository working tree
                  (``None`` when cloning is unavailable or not
                  configured).

    Returns:
        ``AgentPassResult`` with updated memory and created draft info.
    """
    # 1. Read current memory — empty string if missing/unreadable.
    memory_text = load_memory(memory_file, max_chars=settings.max_memory_chars)

    # 2. Verify prior proposals; render ephemeral verified-state tables
    #    passed to the agent as a SEPARATE kwarg (not concatenated onto
    #    memory_text). The tables are recomputed from the DB every pass —
    #    persisting them into the memory ledger would cause a self-
    #    perpetuating leak (the agent echoes memory back verbatim, the
    #    runner persists it, the next tick re-prepends a fresh table on
    #    top, …).
    verified = _verify_prior_proposals(service, settings, source_label)
    combined_verified = _render_verified_summary(verified) if verified else ""

    # 3. Build the recent-proposals block for prompt injection.
    recent = service.recent_proposals_for(source_label, limit=100)
    rp_block = _format_recent_proposals(recent)

    # 4. Invoke the agent callable.
    #
    # Resilience: periodic agents emit a structured Result via
    # PromptedOutput (the providers reject forced tool_choice, so the
    # model must produce schema-valid JSON in free text). A
    # flash-class model occasionally finishes its analysis but never
    # emits a parseable Result — pydantic-ai then raises
    # UnexpectedModelBehavior ("Exceeded maximum output retries")
    # even after the agent's own ``retries`` budget. A periodic pass
    # is BEST-EFFORT: a malformed final emit must NOT hard-error the
    # whole run (which discards the work AND shows up as a scary error
    # on the board). Degrade to a clean no-op instead — zero drafts,
    # memory preserved untouched — and let the next scheduled tick try
    # again. We catch ONLY the output-emit failure class, not arbitrary
    # exceptions (clone/forge/etc. failures happen earlier in
    # run_periodic_pass and must still surface).
    from pydantic_ai.exceptions import UnexpectedModelBehavior

    try:
        res = agent_fn(
            settings=settings,
            memory=memory_text,
            recent_proposals=rp_block,
            verified_proposals=combined_verified,
        )
    except UnexpectedModelBehavior as e:
        log.warning(
            "%s: agent did not emit a parseable structured Result "
            "(%s) — degrading this pass to a no-op (0 drafts, memory "
            "preserved); will retry next tick",
            source_label,
            e,
        )
        return AgentPassResult(
            updated_memory=memory_text,
            drafts_created=[],
            session_id=origin_session or "",
            summary=(
                "⚠ agent did not emit a parseable structured result — pass "
                "degraded to a no-op (this is NOT a clean 0-draft run)"
            ),
        )

    # 5. Create draft tickets for each proposal.
    gap_ids: list[str] = getattr(res, "gap_ids", [])
    # Bespoke results name the same per-draft routing ``draft_repo_ids``.
    draft_target_repo_ids: list[str] = getattr(
        res, "draft_target_repo_ids", None
    ) or getattr(res, "draft_repo_ids", [])
    created: list[dict[str, str]] = []
    verified_gap_ids: list[str] = []
    limit = min(len(res.draft_titles), len(res.draft_bodies))
    if max_drafts is not None:
        limit = min(limit, max_drafts)

    gap_ids, limit = _maybe_collapse_scanner_rollup(
        res, source_label, gap_ids, limit, settings, max_drafts
    )

    # module_size: measure EVERY finding (not just the ``limit`` that get
    # a child ticket) so the epic report below stays complete.
    n_findings = min(len(res.draft_titles), len(res.draft_bodies))
    if source_label == SourceKind.MODULE_SIZE and n_findings:
        commit_sha = module_size_findings.head_sha(repo_dir)
        for i in range(n_findings):
            res.draft_bodies[i] += "\n\n" + module_size_findings.measurement_block(
                repo_dir, res.draft_titles[i], res.draft_bodies[i], commit_sha
            )

    for i in range(limit):
        ticket_info, verified_gap_id = _create_one_draft(
            i,
            res,
            gap_ids,
            draft_target_repo_ids,
            source_label,
            service,
            settings,
            origin_session,
            repo_dir,
        )
        if ticket_info is not None:
            created.append(ticket_info)
        if verified_gap_id:
            verified_gap_ids.append(verified_gap_id)

    if source_label == SourceKind.MODULE_SIZE and n_findings:
        _post_module_size_report(service, settings, res, n_findings, created)

    # 6. Persist the agent's updated memory, stripping any "Filed"
    #    annotations for gap IDs that weren't actually filed this run.
    if res.updated_memory:
        res.updated_memory = _strip_unverified_filed_annotations(
            res.updated_memory, verified_gap_ids
        )
        persist_memory(
            memory_file, res.updated_memory, max_chars=settings.max_memory_chars
        )

    return AgentPassResult(
        updated_memory=res.updated_memory or memory_text,
        drafts_created=created,
        session_id=origin_session or "",
        summary=(getattr(res, "summary", "") or "").strip(),
    )
