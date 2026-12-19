"""CI-debt auto-resume helpers for the worker's blocked-reason recheck pass.

Extracted from :mod:`robotsix_mill.runtime.worker.periodic_passes` so the
orchestrator module stays under the module-size threshold.  The helpers here
form a self-contained cluster unified around resuming ``target_branch_red``-
blocked tickets: they take ``settings``/``repo_config``/``svc``/``forge``
params and touch no mixin instance state.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from ...config import RepoConfig, Settings, target_branch_for

if TYPE_CHECKING:
    from ...core.service import TicketService
    from ...scm.forge import Forge

log = logging.getLogger("robotsix_mill.worker")


_CI_DEBT_NOTE_RE = re.compile(
    r"CI blocked by pre-existing target-branch debt:\s+workflow\(s\)\s+"
    r"(.+?)\s+are failing on the merge target too"
)


def _last_block_reason(
    rows: Sequence[tuple[Any, str | None]],
) -> str | None:
    """Return the note of the event that most recently ENTERED blocked.

    *rows* is ``(state, note)`` in chronological order.

    Not simply the ticket's last note, and not simply its last
    blocked-state note either: a ticket accumulates annotations while it
    sits in BLOCKED — trace links, operator comments, same-state
    re-polls — and every one of them is recorded with ``state=blocked``
    too.  Either shortcut therefore reads an annotation as though it
    were the block reason, and a debt-blocked ticket whose tail had
    moved on became invisible to this pass permanently: it could never
    be auto-resumed however green its target branch went.

    The transition *into* blocked is the only event that carries the
    reason, so that is what this finds.
    """
    from ...core.states import State

    reason: str | None = None
    prev_blocked = False
    for state, note in rows:
        is_blocked = state == State.BLOCKED
        if is_blocked and not prev_blocked:
            reason = note
        prev_blocked = is_blocked
    return reason


def _prose_ci_debt_workflows(
    settings: Settings, repo_config: RepoConfig, ticket_id: str
) -> list[str] | None:
    """Legacy fallback: extract target-branch-debt workflow names from prose.

    Pre-structured blocks carry no ``block_reason``; their only signal is
    the entering-blocked note.  Parse it with ``_CI_DEBT_NOTE_RE`` for
    backward compatibility.  Returns the workflow names, or ``None`` when
    the note is not a CI-debt block (so callers skip the ticket entirely).
    """
    from sqlmodel import col, select

    from ...core import db as core_db
    from ...core.models import TicketEvent

    with core_db.session(settings, repo_config.board_id) as s:
        rows = s.exec(
            select(TicketEvent.state, TicketEvent.note)
            .where(TicketEvent.ticket_id == ticket_id)
            .order_by(col(TicketEvent.id))
        ).all()
    note = (_last_block_reason(rows) or "").strip()
    if not note:
        return None
    m = _CI_DEBT_NOTE_RE.search(note)
    if not m:
        return None
    names_raw = m.group(1).strip()
    if not names_raw:
        return None
    names = [n.strip() for n in names_raw.split(",") if n.strip()]
    return names or None


def _maybe_resume_target_ci(
    svc: TicketService, forge: Forge, target: str, ticket_id: str, names: list[str]
) -> None:
    """Resume a target_branch_red-blocked ticket once its workflows are green.

    Checks the latest run of each named workflow on *target*; when all are
    green the ticket transitions back to IMPLEMENT_COMPLETE with a note
    naming the evidence (workflow run IDs) so the resume is auditable.
    """
    from ...core.states import State

    try:
        latest: dict[str, dict[str, object]] = {}
        for r in forge.list_workflow_runs(branch=target):
            name = str(r.get("name", ""))
            if name and name not in latest:
                latest[name] = r
    except Exception:
        log.warning(
            "blocked-recheck: list_workflow_runs failed for repo %s, "
            "ticket %s — skipping",
            getattr(svc, "board_id", ""),
            ticket_id,
            exc_info=True,
        )
        return

    evidence: list[str] = []
    for name in names:
        run = latest.get(name)
        if run is None:
            return  # no recent run for a named workflow — still blocked
        conclusion = str(run.get("conclusion", "")).lower()
        if conclusion not in {"success", "neutral", "skipped"}:
            return  # still red — blocked
        run_id = run.get("id")
        evidence.append(f"{name}#{run_id}" if run_id else name)

    log.info(
        "blocked-recheck: auto-resuming %s — all CI-debt workflows green on %s: %s",
        ticket_id,
        target,
        ", ".join(evidence),
    )
    try:
        svc.transition(
            ticket_id,
            State.IMPLEMENT_COMPLETE,
            note="[auto-resumed] target-branch CI debt cleared — "
            f"green runs: {', '.join(evidence)}",
        )
    except Exception:
        log.exception(
            "blocked-recheck: transition failed for %s",
            ticket_id,
        )


def _blocked_recheck_pass(
    settings: Settings,
    repo_config: RepoConfig,
) -> None:
    """Check one repo for BLOCKED tickets whose block reason no longer holds.

    Every BLOCKED ticket's machine-checkable reason (``block_reason``) is
    evaluated against live state: ``target_branch_red{workflows}`` checks
    the named workflows' latest run on the target branch, and resumes the
    ticket (back to IMPLEMENT_COMPLETE) when they are all green.  Tickets
    without a structured reason fall back to the legacy prose CI-debt
    parse.  Kinds with no evaluator are skipped — a ticket is never
    resumed unless the reason can be positively verified cleared.
    """
    from ...core.block_reason import TARGET_BRANCH_RED, decode
    from ...core.service import TicketService
    from ...core.states import State
    from ...scm.forge import get_forge

    svc = TicketService(settings, board_id=repo_config.board_id)
    target = target_branch_for(settings, repo_config)
    # Forge is created lazily: a repo with no matching BLOCKED tickets
    # must not require a configured forge (e.g. a synthetic board with no
    # backing repo).
    forge = None

    blocked = svc.list(state=State.BLOCKED)
    for ticket in blocked:
        reason = decode(ticket.block_reason)
        if reason and reason.get("kind") == TARGET_BRANCH_RED:
            raw_workflows = reason.get("workflows")
            if not isinstance(raw_workflows, list):
                continue  # malformed structured reason — skip, never trust it
            names: list[str] | None = [
                str(n).strip() for n in raw_workflows if str(n).strip()
            ]
            if names:
                if forge is None:
                    forge = get_forge(settings, repo_config=repo_config)
                _maybe_resume_target_ci(svc, forge, target, ticket.id, names)
            continue
        # Legacy prose fallback — pre-structured blocks carry no
        # block_reason.  New blocks always record a structured reason, so
        # the rechecker never has to trust prose for them.
        names = _prose_ci_debt_workflows(settings, repo_config, ticket.id)
        if names:
            if forge is None:
                forge = get_forge(settings, repo_config=repo_config)
            _maybe_resume_target_ci(svc, forge, target, ticket.id, names)
