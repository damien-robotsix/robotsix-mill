"""The state-sync agent: cross-surface State enum consistency validation.

Cross-references every State member against all string-literal reference
sites in the codebase — prompts, YAML configs, transition tables, docs,
tests — and files draft tickets for staleness, typos, and missing references.

The mechanical-rename class (a removed pre-rename ``State`` literal that
survives in test names / identifiers / docstrings) is remediated
deterministically: after the agent runs, every stale literal the agent
flagged is re-scanned across the whole tree in one pass and consolidated
into a SINGLE draft keyed on the class (the removed state value), never one
draft per file.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..config import Settings
from .periodic_base import (
    PeriodicAgentResult,
    load_periodic_system_prompt,
    make_agent_runner,
)

SYSTEM_PROMPT: str = load_periodic_system_prompt("state_sync")

MAX_GAPS = 5

StateSyncResult = PeriodicAgentResult

# ---------------------------------------------------------------------------
# Deterministic mechanical-rename remediation
# ---------------------------------------------------------------------------
# A pre-rename ``State`` literal (e.g. ``"human_approval"``) that was removed
# from the enum often survives as a string inside test function names,
# identifiers and docstrings across several files.  Every occurrence is the
# SAME class — a purely mechanical rename to the current canonical value.
# Detection of *which* literals are stale is LLM-driven, but consolidation
# must be deterministic so a single class yields ONE ticket (keyed on the
# class), never one per file across successive runs.

# Legitimate non-stale references that share a removed state value's
# spelling but refer to a real module/class — never stale.  For the
# canonical ``human_approval`` case:
#   src/robotsix_mill/stages/merge/human_approval.py   (real module)
#   HumanApprovalMixin                                  (real class)
#   from .human_approval import HumanApprovalMixin      (import of both)
# Only names/docstrings that embed the *removed state value* are in scope.
_LEGITIMATE_STALE_REFERENCE_MARKERS: tuple[str, ...] = (
    "/human_approval.py",
    "HumanApprovalMixin",
    "human_approval import",
    "import human_approval",
)

# Suffixes scanned for stale state literals.
_SCAN_SUFFIXES: frozenset[str] = frozenset({".py", ".yaml", ".yml", ".md", ".js"})

# A state-sync stale draft title: ``state sync: stale — "<literal>"``.
_STALE_TITLE_RE = re.compile(r"^state\s+sync:\s*stale\b", re.IGNORECASE)


def _snake(value: str) -> str:
    """``"human_approval"`` / ``"HUMAN_ISSUE_APPROVAL"`` -> ``human_issue_approval``."""
    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")


def _is_legitimate(line: str) -> bool:
    return any(marker in line for marker in _LEGITIMATE_STALE_REFERENCE_MARKERS)


def _literal_from_title(title: str) -> str | None:
    """Extract the removed ``State`` literal from a stale draft title.

    Accepts ``state sync: stale — "human_approval"`` (quoted or unquoted,
    any ``—``/``-``/``:``/whitespace separator).
    """
    if not _STALE_TITLE_RE.match(title):
        return None
    quoted = re.search(r'["\']([^"\']+)["\']', title)
    if quoted:
        return quoted.group(1).strip()
    rest = _STALE_TITLE_RE.sub("", title).strip(" \t—–:-'\"").strip()
    return rest or None


@dataclass(frozen=True)
class StaleRenameRef:
    """A single occurrence of a stale pre-rename state literal."""

    literal: str
    canonical: str
    path: str
    line: int


@dataclass(frozen=True)
class ConsolidatedStaleRename:
    """ONE mechanical-rename gap for a single removed state literal, listing
    every occurrence across the whole tree.
    """

    literal: str
    canonical: str
    occurrences: tuple[StaleRenameRef, ...]

    @property
    def gap_id(self) -> str:
        """Dedup key — keyed on the class (the removed state literal), NOT
        the file, so the same class dedups across files and successive runs.
        """
        return f"stale_{_snake(self.literal)}"

    @property
    def title(self) -> str:
        """Draft title for this consolidated class gap."""
        return f'state sync: stale — "{self.literal}"'

    @property
    def body(self) -> str:
        """Draft body listing every occurrence and the mechanical rename."""
        locations = "\n".join(f"- {r.path}:{r.line}" for r in self.occurrences)
        return (
            f'Stale pre-rename State literal "{self.literal}" occurs in '
            f"{len(self.occurrences)} place(s) across the tree. Each is a "
            "mechanical rename (test/identifier/docstring) to the canonical "
            f'State value "{self.canonical}".\n\n'
            f"Occurrences:\n{locations}\n\n"
            "Fix: rename every occurrence to the canonical value "
            f'"{self.canonical}".'
        )


def consolidate_stale_rename_refs(
    refs: Iterable[StaleRenameRef],
) -> list[ConsolidatedStaleRename]:
    """Group stale-state mechanical-rename references by class (the removed
    state literal) and emit ONE consolidated gap per class.
    """
    by_literal: dict[str, list[StaleRenameRef]] = defaultdict(list)
    for ref in refs:
        by_literal[ref.literal].append(ref)
    return [
        ConsolidatedStaleRename(
            literal=literal,
            canonical=by_literal[literal][0].canonical,
            occurrences=tuple(
                sorted(by_literal[literal], key=lambda r: (r.path, r.line))
            ),
        )
        for literal in sorted(by_literal)
    ]


def find_stale_rename_refs(
    root: Path,
    stale_literals: Mapping[str, str],
) -> list[StaleRenameRef]:
    """Deterministically scan the whole source/test/docs tree for string
    occurrences of each pre-rename state literal in ONE pass, skipping
    legitimate non-stale references, and return every occurrence.
    """
    if root is None:
        return []
    refs: list[StaleRenameRef] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix not in _SCAN_SUFFIXES:
            continue
        relative = path.relative_to(root)
        if any(part.startswith(".") for part in relative.parts):
            continue
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError, UnicodeDecodeError:
            continue
        for lineno, line in enumerate(lines, 1):
            if _is_legitimate(line):
                continue
            for literal, canonical in stale_literals.items():
                if literal in line:
                    refs.append(
                        StaleRenameRef(literal, canonical, str(relative), lineno)
                    )
    return refs


def run_deterministic_rename_remediation(
    root: Path,
    stale_literals: Mapping[str, str],
) -> list[ConsolidatedStaleRename]:
    """Batch-detect every occurrence of each removed state literal across the
    whole tree and consolidate each class into a single gap.
    """
    return consolidate_stale_rename_refs(find_stale_rename_refs(root, stale_literals))


def _consolidated_class_body(
    literal: str,
    occurrences: Iterable[StaleRenameRef],
    suggested: str = "",
) -> str:
    """Build a consolidated draft body for one stale literal class, optionally
    prefixed with the agent's own suggested fix text.
    """
    sorted_occurrences = sorted(occurrences, key=lambda r: (r.path, r.line))
    locations = "\n".join(f"- {r.path}:{r.line}" for r in sorted_occurrences)
    prefix = f"{suggested.strip()}\n\n" if suggested.strip() else ""
    return (
        f'{prefix}Stale pre-rename State literal "{literal}" occurs in '
        f"{len(sorted_occurrences)} place(s) across the tree. All are mechanical "
        "renames (test/identifier/docstring) to the canonical State value.\n\n"
        f"Occurrences:\n{locations}"
    )


def _split_kept_drafts(
    result: StateSyncResult,
    by_literal: dict[str, list[StaleRenameRef]],
) -> tuple[tuple[list[str], list[str], list[str], list[str]], dict[str, str]]:
    """Keep drafts whose literal is NOT a flagged stale class (they pass
    through untouched) and collect the agent's first body per stale literal
    as the fix suggestion.  Returns ``(kept_lists, fix_body)``.
    """
    fix_body: dict[str, str] = {}
    for title, body in zip(result.draft_titles, result.draft_bodies, strict=True):
        literal = _literal_from_title(title)
        if literal in by_literal and literal not in fix_body:
            fix_body[literal] = body

    has_targets = bool(result.draft_target_repo_ids)
    kept_titles: list[str] = []
    kept_bodies: list[str] = []
    kept_gap_ids: list[str] = []
    kept_targets: list[str] = []
    for i, title in enumerate(result.draft_titles):
        literal = _literal_from_title(title)
        if literal is not None and literal in by_literal:
            continue  # replaced by the consolidated class draft below
        kept_titles.append(title)
        kept_bodies.append(result.draft_bodies[i])
        kept_gap_ids.append(result.gap_ids[i])
        if has_targets:
            kept_targets.append(result.draft_target_repo_ids[i])
    return (
        (kept_titles, kept_bodies, kept_gap_ids, kept_targets),
        fix_body,
    )


def _remediate_stale_rename_drafts(
    result: StateSyncResult,
    repo_dir: Path | None,
) -> StateSyncResult:
    """Deterministic post-processing of the state-sync agent result.

    The agent flags stale pre-rename ``State`` literals; each literal is a
    mechanical-rename CLASS that may span many files.  This replaces any
    per-file stale draft with ONE consolidated draft per class — batch
    detecting every occurrence across the whole tree in a single scan and
    keying ``gap_id`` on the class (``stale_<literal>``).  Non-stale drafts
    pass through untouched.
    """
    stale_literals = {
        literal
        for title in result.draft_titles
        if (literal := _literal_from_title(title)) is not None
    }
    if not stale_literals or not repo_dir:
        return result

    refs = find_stale_rename_refs(repo_dir, dict.fromkeys(stale_literals, ""))
    by_literal: dict[str, list[StaleRenameRef]] = defaultdict(list)
    for ref in refs:
        by_literal[ref.literal].append(ref)
    if not by_literal:
        return result

    kept, fix_body = _split_kept_drafts(result, by_literal)
    new_titles, new_bodies, new_gap_ids, new_targets = kept
    has_targets = bool(result.draft_target_repo_ids)

    for literal in sorted(by_literal):
        body = _consolidated_class_body(
            literal, by_literal[literal], fix_body.get(literal, "")
        )
        new_titles.append(f'state sync: stale — "{literal}"')
        new_bodies.append(body)
        new_gap_ids.append(f"stale_{_snake(literal)}")
        if has_targets:
            new_targets.append("")

    return StateSyncResult(
        updated_memory=result.updated_memory,
        summary=result.summary,
        draft_titles=new_titles[:MAX_GAPS],
        draft_bodies=new_bodies[:MAX_GAPS],
        gap_ids=new_gap_ids[:MAX_GAPS],
        draft_target_repo_ids=new_targets[:MAX_GAPS] if has_targets else [],
    )


_run_state_sync_agent_impl = make_agent_runner(
    definition_name="state_sync",
    prompt_tail="Perform the state-sync consistency inspection and return your result.",
    max_gaps=MAX_GAPS,
    include_forge_url=True,
)


def run_state_sync_agent(
    *,
    settings: Settings,
    memory: str = "",
    recent_proposals: str = "",
    verified_proposals: str = "",
    repo_dir: Path | None = None,
    definition_override: Any = None,
    board_id: str = "",
) -> StateSyncResult:
    """Run the state-sync agent, then deterministically consolidate the
    mechanical-rename class into ONE draft per removed state literal.
    """
    result = _run_state_sync_agent_impl(
        settings=settings,
        memory=memory,
        recent_proposals=recent_proposals,
        verified_proposals=verified_proposals,
        repo_dir=repo_dir,
        definition_override=definition_override,
        board_id=board_id,
    )
    return _remediate_stale_rename_drafts(result, repo_dir)
