"""Pure spec-quality validation helpers for the refine stage.

These functions check a draft/spec for completeness, emptiness, and
scope readiness.  They are pure (no I/O, no ``self``) and independent of
the approval/state-resolution logic in :mod:`.helpers`, which re-exports
them for backward compatibility (consumers import from ``.helpers``).
"""

from __future__ import annotations

import re

from ...core.text_noop import is_degenerate_body


def _spec_is_degenerate(spec: str | None) -> bool:
    """True when *spec* is empty or a placeholder pointer, not a real spec.

    The refine agent's structured ``spec_markdown`` occasionally collapses
    to a short reference like ``"(see spec above)"`` — non-empty, so the
    bare ``not spec.strip()`` guard misses it, and refine writes the
    pointer straight into the canonical ``description.md`` (blanking the
    ticket body on the board). Treat such degenerate output as "no spec"
    so refine falls back to the original draft instead of clobbering it.

    Thin wrapper over :func:`core.text_noop.is_degenerate_body`, which is
    shared with the ticket-spawning agents so a body they would file and a
    spec refine would reject can never disagree.
    """
    return is_degenerate_body(spec)


def _draft_is_near_empty(draft: str, min_chars: int = 50) -> bool:
    """True when *draft* is empty or trivially short after stripping.

    Strips markdown headings (``## …``, ``# …``), code fences and their
    content, and whitespace.  If the remaining text is under *min_chars*,
    the draft is considered near-empty and the fast-path must not fire.

    The default threshold of 50 characters catches completely empty
    descriptions (the 968f scenario) while allowing short-but-legitimate
    mechanical drafts (e.g. "Rename X to Y in file Z") to still fast-path.
    """
    if not draft or not draft.strip():
        return True
    # Strip markdown heading lines (## ..., # ...)
    stripped = re.sub(r"^\s*#{1,6}\s+.*$", "", draft, flags=re.MULTILINE)
    # Strip fenced code blocks and their content
    stripped = re.sub(r"```[^\n]*\n.*?```", "", stripped, flags=re.DOTALL)
    stripped = stripped.strip()
    return len(stripped) < min_chars


def _fast_path_scope_checks(draft: str) -> dict[str, str | bool]:
    """Run pre-auto-approve scope checks on *draft*.

    Returns a dict mapping check names to string results (``"pass"`` /
    ``"fail: <reason>"``) suitable for a triage note.

    Checks:

    - **empty/near-empty**: passes when the draft has ≥ 50 chars after
      stripping headings and code fences.
    - **file count**: passes when the draft mentions ≤ 7 distinct
      backtick-enclosed file paths (a heuristic for single-implement-run
      scope).  More than 7 signals a multi-file change that likely
      exceeds one PR.
    """
    checks: dict[str, str | bool] = {}
    # --- emptiness ---
    if _draft_is_near_empty(draft):
        checks["empty"] = "fail: draft is empty or < 50 chars after stripping"
    else:
        checks["empty"] = "pass"

    # --- file-count scope ---
    path_count = _count_distinct_backtick_paths(draft)
    if path_count > 7:
        checks["scope"] = (
            f"fail: {path_count} distinct file paths — "
            "likely exceeds single-implement-run scope"
        )
    else:
        checks["scope"] = f"pass ({path_count} files)"
    return checks


_PATH_RE = re.compile(r"`([^`]*/[^`]*\.[a-zA-Z]{1,10})`")


def _count_distinct_backtick_paths(text: str) -> int:
    """Return the number of distinct backtick-enclosed file paths in *text*."""
    return len(set(_PATH_RE.findall(text)))


def _draft_has_complete_spec(text: str) -> bool:
    """True when *text* is already a self-contained spec.

    Heuristic: the draft contains a markdown ``## Problem`` heading AND
    at least one of ``## Scope`` / ``## Acceptance criteria`` (case-
    insensitive, matched only on markdown heading lines). This guards the
    CI fast-path: a CI ticket whose draft is a raw error dump with no
    scope section still routes to the full refine agent.
    """
    if not text or not text.strip():
        return False

    # Match headings only at the start of a line (allow leading whitespace)
    # with 1-6 `#` characters.
    def _has_heading(title: str) -> bool:
        return bool(
            re.search(
                r"^\s*#{1,6}\s+" + re.escape(title) + r"\b",
                text,
                re.IGNORECASE | re.MULTILINE,
            )
        )

    if not _has_heading("Problem"):
        return False
    return any(_has_heading(h) for h in ("Scope", "Acceptance criteria", "Acceptance"))


# ---------------------------------------------------------------------------
# consolidated-docs / sync-check class detection
# ---------------------------------------------------------------------------
#
# A draft proposing "consolidate duplicated <X>" or "add a check keeping
# <X> in sync across files" (docs-sync remediations) is only as sound as
# its enumeration of the duplicated copies.  Live chain
# (robotsix-linkedin, 2026-11-19): a finding enumerated 'five places'
# for a duplicated config table, the sync check it spawned hardcoded
# exactly those five, and a sixth copy (chat-skill.md) drifted
# undetected.  These detectors gate the refine mechanical fast-path so a
# hardcoded enumeration cannot auto-approve without a content-marker
# discovery sweep, and the refine agent's prompt rule
# (agent_definitions/refine.yaml) performs that sweep.

# Class markers: a draft that consolidates duplicated content or keeps
# content in sync across files.  Small, extensible list — no NLP
# generalisation (same convention as ``_OPS_SHAPE_PATTERNS`` in
# stages/refine/helpers.py).
_SYNC_CHECK_CLASS_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bconsolidat\w*\s+(?:the\s+)?duplicat\w*", re.IGNORECASE),
    re.compile(
        r"\bduplicat\w*\s+(?:the\s+)?"
        r"(?:cop(?:y|ies)|config|doc|content|table|settings)",
        re.IGNORECASE,
    ),
    re.compile(r"\bcop(?:y|ies)\s+of\s+(?:the\s+)?(?:same|this|that)", re.IGNORECASE),
    re.compile(r"\bkeep\w*\s+[^\n]{0,80}\bin sync\b", re.IGNORECASE),
    re.compile(r"\bin sync\s+across\b", re.IGNORECASE),
    re.compile(r"\bsync[- ]check\b", re.IGNORECASE),
    re.compile(r"\bout\s+of\s+sync\b", re.IGNORECASE),
    re.compile(r"\b(?:doc|content|config|settings?)\s+drift\b", re.IGNORECASE),
)

# Evidence that the content-marker discovery step actually ran: a tree
# grep over a stable anchor, or explicit discovery narration.  A bare
# enumerated "verified set" / hardcoded file list is deliberately NOT
# evidence — that is precisely the incomplete-enumeration failure mode
# this gate exists to route around.
_DISCOVERY_EVIDENCE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bgit grep\b", re.IGNORECASE),
    re.compile(r"\bcontent-marker discovery\b", re.IGNORECASE),
    re.compile(r"\bgrep-discovered\b", re.IGNORECASE),
    re.compile(r"\bevery file containing\b", re.IGNORECASE),
    re.compile(r"\bsibling cop(?:y|ies)\b", re.IGNORECASE),
)


def _sync_check_class_marker(text: str) -> str | None:
    """Return the matched substring of the first consolidated-docs /
    sync-check class pattern in *text*, or ``None``.

    Pure function — used by the refine fast-path gate to decide whether
    a draft proposes consolidating duplicated content or keeping content
    in sync across files.
    """
    for pattern in _SYNC_CHECK_CLASS_PATTERNS:
        m = pattern.search(text or "")
        if m is not None:
            return m.group(0)
    return None


def _spec_evidences_discovery(text: str) -> bool:
    """True when *text* carries evidence that a content-marker discovery
    sweep ran (a tree grep over an anchor, or explicit discovery
    narration).  A hardcoded "verified set" list with no discovery
    evidence returns False.
    """
    return any(p.search(text or "") for p in _DISCOVERY_EVIDENCE_PATTERNS)


def _sync_check_gate_blocks(text: str) -> str | None:
    """Return the matched class marker when the refine fast-path must
    NOT auto-approve *text*, else ``None``.

    A consolidated-docs / sync-check draft is auto-approvable only when
    its verified set equals the grep-discovered set of sibling copies.
    A hardcoded enumeration with no discovery evidence is exactly the
    incomplete-set failure mode (the live robotsix-linkedin chain) — so
    it must fall through to the full refine agent, whose prompt rule
    performs the content-marker discovery step, instead of fast-path
    approving.
    """
    marker = _sync_check_class_marker(text)
    if marker is None:
        return None
    return None if _spec_evidences_discovery(text) else marker


# ---------------------------------------------------------------------------
# shared-adoption / parity-presumption gate
# ---------------------------------------------------------------------------
#
# A draft whose scope is adopting a shared library / pre-commit hook /
# format (swap a hand-rolled implementation for the shared one, add a
# shared hook, convert fields per a shared check) — or that itself
# demands a parity check — is the exact failure mode that twice ended in
# a 3-day-BLOCKED implement ASK_USER (robotsix-linkedin, 2026-10/11).
# The mechanical fast-path APPROVE asserts parity / "no behavior change"
# / "no external impact" from a shallow reading, but it never reads the
# target repo, so its claim is unverified: the shared health router swap
# was approved as "preserving payload/path parity" yet the shared payload
# dropped the documented ``auth_configured`` field, and the check-secret-
# str hook conversion was approved "no external impact" yet broke
# empty-string-defaults/rollback semantics on file-PATH config fields.
# Such a draft MUST fall through to the full refine agent, whose prompt
# rule (agent_definitions/refine.yaml) enumerates and verifies each
# parity dimension before the spec can stand.

# Class markers: the spec's scope is adopting a shared library / hook /
# format.  Small, extensible list — no NLP generalisation (same
# convention as the sync-check detectors above).
_ADOPTION_CLASS_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\buse (?:the )?shared\b", re.IGNORECASE),
    re.compile(
        r"\bshared\s+(?:\w+\s+){0,3}"
        r"(?:router|lib(?:rary)?|helper|utility|implementation|"
        r"function|class|module|component|hook|check)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\breplace\s+(?:the\s+)?hand-rolled\b", re.IGNORECASE),
    re.compile(r"\bhand-rolled\b", re.IGNORECASE),
    re.compile(r"\bpre-commit hook\b", re.IGNORECASE),
    re.compile(r"\bcheck-secret-str\b", re.IGNORECASE),
    re.compile(r"\badd(?:ing)?\s+(?:the\s+)?\S+\s+hook\b", re.IGNORECASE),
    re.compile(
        r"\b(?:adopt|adopting|migrat\w*\s+to)\s+"
        r"(?:the\s+)?(?:shared|standard|new|this)\b",
        re.IGNORECASE,
    ),
)

# Parity-demand markers: the draft itself requires a parity check that
# the fast-path cannot carry out (it never reads the code).
_PARITY_DEMAND_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bverify(?:ing)?\s+[^\n]{0,80}\bparity\b", re.IGNORECASE),
    re.compile(r"\bconfir\w*\s+[^\n]{0,80}\bparity\b", re.IGNORECASE),
    re.compile(r"\bparity check\b", re.IGNORECASE),
    re.compile(r"\bpayload\s*(?:/|and|&|,)\s*path\s+parity\b", re.IGNORECASE),
)


def _adoption_class_marker(text: str) -> str | None:
    """Return the matched substring of the first shared-adoption class
    pattern in *text*, or ``None``.

    Pure function — used by the refine fast-path gate to decide whether
    a draft adopts a shared library / hook / format rather than making a
    standalone change.
    """
    for pattern in _ADOPTION_CLASS_PATTERNS:
        m = pattern.search(text or "")
        if m is not None:
            return m.group(0)
    return None


def _parity_demand_marker(text: str) -> str | None:
    """Return the matched substring of the first parity-demand pattern in
    *text*, or ``None``.
    """
    for pattern in _PARITY_DEMAND_PATTERNS:
        m = pattern.search(text or "")
        if m is not None:
            return m.group(0)
    return None


def _parity_gate_blocks(text: str) -> str | None:
    """Return the matched marker when the refine fast-path must NOT
    auto-approve *text*, else ``None``.

    Blocks (a) a draft that itself demands a parity check, and (b) a
    shared-adoption draft — where the fast-path APPROVE reason asserts
    parity / "no behavior change" from a shallow reading that never
    reads the target repo (live robotsix-linkedin incidents: shared
    health router payload dropped ``auth_configured``; check-secret-str
    conversion broke config empty-string/rollback semantics).  Falls
    through to the full refine agent, whose prompt rule verifies each
    parity dimension.
    """
    demand = _parity_demand_marker(text)
    if demand is not None:
        return demand
    return _adoption_class_marker(text)


# ---------------------------------------------------------------------------
# git-pinned shared-dependency / origin-main-HEAD premise gate
# ---------------------------------------------------------------------------
#
# A draft whose conclusion ("no code change warranted", "the shared
# dependency cannot substitute", "fix already shipped elsewhere", "no
# new library needed") rests on a claim about a git-pinned shared
# dependency (robotsix-http, robotsix-ui, …) or about origin/main HEAD
# state is the exact failure mode recorded on robotsix-central-deploy
# (2026-12): specs were auto-approved asserting `robotsix_http.testing`
# / `robotsix_http.fastapi.register_exception_handlers` /
# `create_health_router` exist at the pinned rev (c5794723 = v0.3.3,
# which ships only client.py + retry.py) and that commits c5794723 /
# 3452774c "already shipped the fix" at origin/main — all false.  The
# mechanical fast-path never resolves the actually-pinned rev (it does
# not assume the fleet-current HEAD of the shared dep is what the repo
# pins) and never checks that origin/main HEAD actually contains the
# cited fix (a `git revert` leaves the original fix in history while
# absent at HEAD), so its "no change" conclusion is unverified and the
# implement pass later produces an empty diff or stalls in a BLOCKED
# ASK_USER.  Such a draft MUST fall through to the full refine agent,
# whose prompt rule (agent_definitions/refine.yaml) resolves the pinned
# rev and confirms the claimed symbol / the origin/main HEAD state
# before auto-approving.

# Class markers: the spec's scope asserts a fact about a git-pinned
# shared dependency or about origin/main HEAD.  Small, extensible list —
# no NLP generalisation (same convention as the detectors above).
_PINNED_DEP_CLASS_PATTERNS: tuple[re.Pattern[str], ...] = (
    # Named git-pinned shared dependencies.
    re.compile(r"\brobotsix[-_]http\b", re.IGNORECASE),
    re.compile(r"\brobotsix[-_]ui\b", re.IGNORECASE),
    # Explicit pin-rev / pin-sha language.
    re.compile(r"\bgit-pinned\b", re.IGNORECASE),
    re.compile(r"\bpinned\s+(?:rev|sha|commit|revision)\b", re.IGNORECASE),
    re.compile(r"\bat the pinned rev\b", re.IGNORECASE),
    # "already shipped / fixed / implemented elsewhere" claims.
    re.compile(
        r"\balready\s+(?:shipped|fixed|implemented|landed|addressed)\b", re.IGNORECASE
    ),
    re.compile(r"\bshipped\s+elsewhere\b", re.IGNORECASE),
    # "no new library / dependency needed" (implies a symbol exists at
    # the pinned rev without verifying it).
    re.compile(r"\bno new lib(?:rary)? needed\b", re.IGNORECASE),
    re.compile(r"\bno new dep(?:endency)? needed\b", re.IGNORECASE),
    # Substitution-impossibility conclusions.
    re.compile(r"\bcannot substitute\b", re.IGNORECASE),
    re.compile(r"\bsubstitution is impossible\b", re.IGNORECASE),
    # origin/main HEAD-state claims.
    re.compile(r"\borigin/main\b", re.IGNORECASE),
)


def _pinned_dep_class_marker(text: str) -> str | None:
    """Return the matched substring of the first git-pinned
    shared-dependency / origin-main-HEAD premise pattern in *text*, or
    ``None``.

    Pure function — used by the refine fast-path gate to decide whether
    a draft's conclusion rests on a claim about a git-pinned shared
    dependency or about origin/main HEAD state.
    """
    for pattern in _PINNED_DEP_CLASS_PATTERNS:
        m = pattern.search(text or "")
        if m is not None:
            return m.group(0)
    return None


def _pinned_dep_gate_blocks(text: str) -> str | None:
    """Return the matched marker when the refine fast-path must NOT
    auto-approve *text*, else ``None``.

    Blocks a draft whose "no change" / "cannot substitute" / "already
    shipped elsewhere" / "no new library needed" conclusion rests on a
    claim about a git-pinned shared dependency or about origin/main HEAD
    state (live robotsix-central-deploy 2026-12: pinned robotsix-http
    rev c5794723 asserted to ship `fastapi.py` / `testing.py` when it
    ships only client.py + retry.py; commits "already shipped" at
    origin/main when they were absent at HEAD).  Falls through to the
    full refine agent, whose prompt rule resolves the actually-pinned
    rev and confirms the claimed symbol / the origin/main HEAD state
    before the spec can stand.
    """
    return _pinned_dep_class_marker(text)


# ---------------------------------------------------------------------------
# shared-helper-migration / API-hostability gate
# ---------------------------------------------------------------------------
#
# A draft that proposes migrating the consumer's hand-rolled scaffolding
# to a NAMED shared-helper API ("so the per-repo scaffolding disappears",
# "migrate <repo> to consume robotsix_http.testing.create_test_client")
# cannot be APPROVEd from the fast-path's shallow reading: the fast-path
# never resolves the shared helper's published signature, so it cannot
# confirm the helper actually accepts the consumer's construction (an
# existing `app` / `create_app`, `dependency_overrides` injection, etc.).
# Live robotsix-browser (2026-12): a migration draft naming
# `robotsix_http.testing.create_test_client` was auto-approved as a
# mechanical swap, but that helper builds a GENERIC bootstrap app
# (`create_test_app()`) and accepts no `app` argument — every test that
# constructs the real app (`from fastapi.testclient import TestClient`;
# `app.dependency_overrides[...] = ...; with TestClient(app)`) would
# point at a different app with none of the browser routes.  The
# implement pass hit ASK_USER and the ticket escalated to BLOCKED after
# 3 days.  Fall through to the full refine agent, whose prompt rule
# (agent_definitions/refine.yaml) resolves the shared helper's signature
# and confirms it can host the consumer's app before APPROVE can stand.

# Class markers: the draft migrates the consumer's scaffolding to a
# named shared-helper API.  Small, extensible list — no NLP
# generalisation (same convention as the other detectors).
_SHARED_HELPER_MIGRATION_CLASS_PATTERNS: tuple[re.Pattern[str], ...] = (
    # Canonical "so the per-repo scaffolding disappears" claim.
    re.compile(r"\bper-repo scaffolding disappears\b", re.IGNORECASE),
    re.compile(r"\bscaffolding\s+disappears\b", re.IGNORECASE),
    # "migrate <consumer> to <consume|use|adopt|swap in> ... helper".
    re.compile(
        r"\bmigrat\w*\s+[^\n]{0,120}\b"
        r"(?:consume|use|adopt|swap(?: in)?|build on)\b"
        r"[^\n]{0,80}\b(?:helper|helpers|testing|scaffolding)\b",
        re.IGNORECASE,
    ),
    # Adopt/consume a named fleet shared-helper API (dotted reference,
    # e.g. `robotsix_http.testing.create_test_client`).
    re.compile(
        r"\b(?:consume|use|adopt)\s+robotsix[-_]\w+(?:[-_]\w+)*"
        r"\.\w+(?:\.\w+)*\b",
        re.IGNORECASE,
    ),
)


def _shared_helper_migration_class_marker(text: str) -> str | None:
    """Return the matched substring of the first shared-helper-migration
    class pattern in *text*, or ``None``.

    Pure function — used by the refine fast-path gate to decide whether
    a draft migrates the consumer's scaffolding to a named shared-helper
    API whose signature the fast-path cannot verify.
    """
    for pattern in _SHARED_HELPER_MIGRATION_CLASS_PATTERNS:
        m = pattern.search(text or "")
        if m is not None:
            return m.group(0)
    return None


def _shared_helper_migration_gate_blocks(text: str) -> str | None:
    """Return the matched marker when the refine fast-path must NOT
    auto-approve *text*, else ``None``.

    Blocks a draft that proposes migrating the consumer's hand-rolled
    scaffolding to a named shared-helper API ("so the per-repo
    scaffolding disappears", "migrate <repo> to consume <sharedlib>.<mod>
    .<helper>").  The fast-path cannot verify that the shared helper's
    published signature hosts the consumer's app (an existing `app` /
    `create_app`, or `dependency_overrides` injection) — live
    robotsix-browser 2026-12: `robotsix_http.testing.create_test_client`
    builds a generic bootstrap app and accepts no `app`, so every test
    that constructs the real app would point at a different app and
    fail; auto-approval escalated to a 3-day-BLOCKED implement ASK_USER.
    Falls through to the full refine agent, whose prompt rule resolves
    the shared helper's signature and confirms API hostability before
    APPROVE can stand.
    """
    return _shared_helper_migration_class_marker(text)
