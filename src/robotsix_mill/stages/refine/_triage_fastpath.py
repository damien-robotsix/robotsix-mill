"""Fast-path triage helpers for the refine stage.

Extracted from ``_triage.py`` (module-size split): the shared
outcome builder ``_triage_outcome``, the SKIP->NO_CHANGE
classification cluster (``_skip_reason_asserts_noop`` /
``_draft_is_placeholder`` / ``_triage_skip_is_noop``), and the
split-child fast-path (``split_child_fast_path``).  The root
``_triage`` module imports these back in and re-exports
``_triage_outcome`` and ``split_child_fast_path`` so existing
call sites and tests keep resolving ``_triage.<name>``.
"""

from __future__ import annotations

import re

from ...core.models import Ticket
from ...core.states import State
from ...core.text_noop import is_degenerate_body
from ...core.workspace import Workspace
from ..base import Outcome, StageContext

# ---------------------------------------------------------------------------
# SKIP -> NO_CHANGE classification
# ---------------------------------------------------------------------------

# Lower-case substrings in a triage SKIP reason that assert there is
# nothing to implement.  In mill semantics SKIP means "the draft is
# ALREADY an implementation-ready spec — route to implement"; the discard
# verdict for nothing-to-do / no-op / placeholder drafts is NO_CHANGE.
# A SKIP reason that instead says there is nothing to do is a category
# error that would route a nothing-to-do draft straight to implement with
# auto-approve (live noop-8835), so we guard against it deterministically.
_SKIP_NOOP_MARKERS: tuple[str, ...] = (
    "nothing to implement",
    "nothing to do",
    "nothing to change",
    "nothing to do here",
    "no actionable work",
    "no action needed",
    "no changes needed",
    "deliberate no-op",
    "nothing to flag",
    "not actionable",
    "no work to do",
    "no-op",
)


def _skip_reason_asserts_noop(reason: str | None) -> bool:
    """Return ``True`` when a triage SKIP *reason* asserts there is nothing to do.

    SKIP legitimately means "the draft is already an implementation-ready
    spec — route to implement."  A SKIP reason that instead says there is
    nothing to implement is a category error: the discard verdict is
    NO_CHANGE.  Conservative substring match on the lower-cased reason.
    """
    t = (reason or "").strip().lower()
    if not t:
        return False
    return any(m in t for m in _SKIP_NOOP_MARKERS)


def _draft_is_placeholder(draft: str | None) -> bool:
    """Return ``True`` when *draft* is a placeholder with no actionable content.

    Reuses :func:`core.text_noop.is_degenerate_body` — the shared, vetted
    placeholder detector (empty / punctuation-only / short pointer phrases
    like "tbd", "see above", "see spec").  Keyed on placeholder content, not
    raw length, so genuinely terse but real mechanical specs ("Rename
    ``foo.py`` to ``bar.py``") are never mistaken for a no-op.
    """
    return is_degenerate_body(draft)


def _triage_skip_is_noop(reason: str | None, draft: str | None) -> bool:
    """Return ``True`` when a SKIP verdict actually means "nothing to do".

    Coerces a SKIP to NO_CHANGE when the classifier's reason text asserts
    there is nothing to implement, or the draft body is a placeholder with
    no actionable content.  Either signal means routing straight to
    implement with auto-approve would run a real implement pass on a
    nothing-to-do draft (live noop-8835).
    """
    return _skip_reason_asserts_noop(reason) or _draft_is_placeholder(draft)


def _triage_outcome(
    ctx: StageContext,
    ws: Workspace,
    draft: str,
    ticket_id: str,
    reason: str,
    *,
    source: str | None = None,
    triage_note: str | None = None,
    write_file_map_args: list[dict[str, str]] | None = None,
    extract_paths_from_draft: bool = False,
    state: State | None = None,
) -> Outcome:
    """Write draft-original.md and file_map.json, then return an Outcome.

    Encapsulates the repeated 3-statement pattern found across triage
    decision handlers: write draft-original.md, write file_map.json,
    and return an ``Outcome`` (either resolved via
    ``resolved_outcome``, or a direct ``Outcome(state, reason)`` when
    *state* is provided).
    """
    # Imported here (not at module scope) to avoid a package-level import
    # cycle: ``refine/__init__ -> core -> gates -> _triage ->
    # _triage_fastpath``, and this module must not reach back into the
    # ``refine`` package while it is still being initialised.
    from . import _reconcile, _result_paths

    (ws.artifacts_dir / "draft-original.md").write_text(
        draft if draft else "(title-only ticket, no body provided)",
        encoding="utf-8",
    )

    if extract_paths_from_draft:
        _PATH_RE = re.compile(r"`([^`]*/[^`]*\.[a-zA-Z]{1,10})`")
        extracted = _PATH_RE.findall(draft)
        if extracted:
            _reconcile.write_file_map(
                ws,
                [{"file": p, "note": "from draft"} for p in extracted],
                only_if_absent=True,
            )
        else:
            _reconcile.write_file_map(ws, [], only_if_absent=True)
    elif write_file_map_args is not None:
        _reconcile.write_file_map(ws, write_file_map_args, only_if_absent=True)
    else:
        _reconcile.write_file_map(ws, [], only_if_absent=True)

    if state is not None:
        return Outcome(state, reason)

    return _result_paths.resolved_outcome(
        ctx,
        draft,
        ticket_id,
        reason,
        source=source,
        triage_note=triage_note,
    )


# ---------------------------------------------------------------------------
# split-child fast-path
# ---------------------------------------------------------------------------


def split_child_fast_path(
    ctx: StageContext,
    ticket: Ticket,
    draft: str,
    ws: Workspace,
    reviewer_comments: str | None,
) -> Outcome | None:
    """Skip re-refinement for split children.

    A child ticket created from a split already has a refined
    spec in its description.md.  Detect this by checking whether
    the parent is CLOSED with a "split into" note — the canonical
    signal that this ticket's description is already the refined
    output.  When children are reparented to an umbrella epic
    the direct parent is no longer CLOSED, so also check the
    ticket's own history for a "split from" transition note.
    We must NOT short-circuit for retrospect-spawned drafts
    (whose parent is also CLOSED but for a different reason and
    whose description is a raw draft, not a spec).
    IMPORTANT: even split children must fall through to the full
    refine agent when there are open reviewer comments — the
    human requested changes that the spec must address.

    Returns an :class:`Outcome` to short-circuit, or ``None`` to fall
    through to the full pipeline.
    """
    from . import _reconcile

    is_split_child = False
    if ticket.parent_id is not None:
        parent = ctx.service.get(ticket.parent_id)
        if parent is not None and parent.state == State.CLOSED:
            parent_history = ctx.service.history(parent.id)
            is_split_child = any(
                ev.state == State.CLOSED
                and ev.note
                and ev.note.startswith("split into")
                for ev in parent_history  # type: ignore[attr-defined]
            )
    if not is_split_child:
        own_history = ctx.service.history(ticket.id)
        is_split_child = any(
            ev.note and ev.note.startswith("split from")
            for ev in own_history  # type: ignore[attr-defined]
        )
    if not (is_split_child and not reviewer_comments):
        return None

    _reconcile.write_triage_complexity(ws, "simple")

    spec = draft
    if not spec.strip():
        return Outcome(State.BLOCKED, "split child has empty description")
    return _triage_outcome(
        ctx,
        ws,
        spec,
        ticket.id,
        "split child — spec already refined",
        source=ticket.source,
    )
