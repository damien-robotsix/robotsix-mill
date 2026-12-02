"""Operator-resolution helpers for the implement scope guardrail.

Split out of :mod:`.validation`.  These helpers read the operator's
answer to a prior scope-triage ESCALATE back out of history/comments
(:func:`_operator_escalation_resolution`, :class:`_OperatorResolution`)
and spawn child scope-split tickets for EXPAND overflow
(:func:`_spawn_scope_split_tickets`).  :mod:`.validation` re-exports
these names so the original import path keeps working.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from ...core.models import Ticket, TicketEvent, TicketKind
from ...core.states import State
from ..base import StageContext
from ._shared import _BACKTICK_RE, log

# --- operator resolution of a prior scope-triage ESCALATE ---
# The scope gate judges the spec text and the diff only.  When it
# ESCALATEs and the operator resumes with a note confirming the file is in
# scope, the next pass used to re-escalate word for word (e710,
# 2026-10-26) until the operator rewrote the spec itself.  These helpers
# read the operator's answer back out of history/comments.
_ESCALATE_PREFIX = "scope-triage ESCALATE"
_OOS_MARKER = "— out-of-scope: "
_OPERATOR_COMMENT_AUTHORS = frozenset({"user", "operator"})
_ACCEPT_RE = re.compile(
    r"\b(in[ -]scope|accept(?:s|ed)?|confirm(?:s|ed)?|approve[sd]?)\b", re.IGNORECASE
)
_REJECT_RE = re.compile(
    r"\b(revert|reject(?:s|ed)?|remove|drop|out[ -]of[ -]scope|scope creep)\b",
    re.IGNORECASE,
)
# Mirrors blocked_auto_resume_runner.AUTO_RESUME_MARKER: an automatic
# retry embeds the block note (file names included) and must never count
# as an operator decision.
_AUTO_RESUME_MARKER = "[auto-resume"


@dataclass
class _OperatorResolution:
    """Operator answer to the latest scope-triage ESCALATE on a ticket."""

    escalated_files: list[str] = field(default_factory=list)
    notes: list[tuple[str, str]] = field(default_factory=list)  # (ts, text)

    def accepted_files(self) -> dict[str, str]:
        """Map each escalated file the notes accept to the accepting note's ts.

        A note naming a file (full path or basename) accepts it unless it
        reads as a rejection; a note naming none of them accepts all of
        them when it says "in scope" / "accepted" / "confirmed".
        """
        accepted: dict[str, str] = {}
        for ts, text in self.notes:
            says_accept = bool(_ACCEPT_RE.search(text))
            says_reject = bool(_REJECT_RE.search(text))
            named = [
                f for f in self.escalated_files if f in text or Path(f).name in text
            ]
            if named:
                if says_accept or not says_reject:
                    for f in named:
                        accepted.setdefault(f, ts)
            elif says_accept:
                for f in self.escalated_files:
                    accepted.setdefault(f, ts)
        return accepted

    def render(self) -> str:
        files = ", ".join(f"`{f}`" for f in self.escalated_files)
        lines = [f"Previous scope-triage ESCALATE named: {files}"]
        lines += [f"- [{ts}] {text}" for ts, text in self.notes]
        return "\n".join(lines)


def _operator_escalation_resolution(
    service: Any, ticket_id: str
) -> _OperatorResolution | None:
    """Return the operator's resolution of the latest scope-triage ESCALATE.

    Collects the ``blocked → ready`` transition notes and operator/author
    comments newer than that ESCALATE, ignoring automatic resumes.
    Returns ``None`` when there was no prior ESCALATE or no operator note.
    Best-effort: a history/comment read failure yields ``None``.
    """
    try:
        events: list[TicketEvent] = service.history(ticket_id)
        last = next(
            (
                ev
                for ev in reversed(events)
                if ev.state is State.BLOCKED
                and (ev.note or "").startswith(_ESCALATE_PREFIX)
            ),
            None,
        )
        if last is None:
            return None
        note = last.note or ""
        tail = note.rsplit(_OOS_MARKER, 1)[1] if _OOS_MARKER in note else ""
        escalated = _BACKTICK_RE.findall(tail)
        texts: list[tuple[str, str]] = []
        seen: set[str] = set()

        def _add(at: datetime, text: str) -> None:
            text = text.strip()
            if not text or _AUTO_RESUME_MARKER in text or text in seen:
                return
            seen.add(text)
            texts.append((at.isoformat(timespec="seconds"), text))

        # Only ``blocked → ready`` transition notes count: other stages
        # also move tickets to READY with free text (review
        # REQUEST_CHANGES, rebase, ci-fix) that may name the file
        # without being an operator decision.
        prev_state: State | None = None
        for ev in events:
            was_blocked = prev_state is State.BLOCKED
            prev_state = ev.state
            if (
                ev.at <= last.at
                or ev.state is not State.READY
                or not was_blocked
                or not ev.note
            ):
                continue
            text = ev.note
            if text.startswith("resumed from blocked"):
                if "; override: " not in text:
                    continue
                text = text.split("; override: ", 1)[1]
            elif text.startswith("scope-triage"):
                continue
            _add(ev.at, text)
        for c in service.list_comments(ticket_id):
            if c.created_at > last.at and c.author in _OPERATOR_COMMENT_AUTHORS:
                _add(c.created_at, c.body)
    except Exception:
        log.warning(
            "%s: could not read operator scope resolution", ticket_id, exc_info=True
        )
        return None
    if not texts:
        return None
    return _OperatorResolution(escalated_files=escalated, notes=texts)


def _spawn_scope_split_tickets(
    ctx: StageContext,
    parent: Ticket,
    expand_files: list[str],
    justification: str,
) -> list[str]:
    """Create child tickets for files that exceeded the EXPAND cap.

    Each child ticket is a draft describing the scope expansion that
    the parent's scope-triage agent approved but that hit the
    per-ticket EXPAND ceiling.  The refine pass on each child will
    produce a proper spec.

    Returns the ids of the created child tickets.
    """
    board_id = parent.board_id or None
    file_list = ", ".join(f"`{f}`" for f in expand_files)
    title = (
        f"scope split from {parent.id}: "
        + ", ".join(expand_files[:3])
        + ("…" if len(expand_files) > 3 else "")
    )[:120]
    description = (
        "## Scope split\n\n"
        f"Parent ticket `{parent.id}` hit the scope-triage EXPAND cap. "
        "The following out-of-scope files were approved for expansion "
        "but the parent's implement loop was parked to prevent churn.\n\n"
        f"**Files:** {file_list}\n\n"
        f"**Scope-triage justification:** {justification}\n\n"
        f"(Spawned from parent `{parent.id}`.)"
    )
    try:
        child = ctx.service.create(
            title,
            description,
            source="agent",
            kind=TicketKind.TASK,
            board_id=board_id,
            priority=parent.priority,
        )
    except Exception as exc:
        # A failure to spawn the split must NOT FATALLY block the parent.
        # A freshly-created TASK ticket is already DRAFT, so there is no
        # transition to apply here; if creation itself fails, log and skip
        # the split so the caller parks/blocks the parent gracefully instead
        # of propagating an exception (e.g. a state-machine TransitionError)
        # onto it.
        log.error(
            "%s: failed to spawn scope-split child ticket: %s — skipping split",
            parent.id,
            exc,
        )
        return []
    child_id = child.id
    # The freshly-created child is already DRAFT (the TASK default), so no
    # transition is needed — an explicit draft -> draft transition is illegal
    # (TransitionError) and would FATALLY block the parent.
    log.info(
        "%s: spawned scope-split child %s for %d file(s)",
        parent.id,
        child_id,
        len(expand_files),
    )
    return [child_id]
