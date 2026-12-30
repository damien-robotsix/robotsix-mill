"""Validation mixin: scope guardrail and scope triage.

The prerequisite gate and baseline check live in :mod:`.validation_baseline`
(:class:`~.validation_baseline.BaselineGateMixin`), mixed in below.
"""

from __future__ import annotations

import configparser
import fnmatch
import posixpath
import re
import subprocess
import tomllib
from pathlib import Path
from typing import Any

import yaml

from ...config import target_branch_for
from ...core.models import Ticket, TicketEvent
from ...core.states import State
from ...scm.vcs import git_ops
from ..base import Outcome, StageContext
from ._base import _ImplementStageBase
from ._shared import (
    _BACKTICK_RE,
    _FLOOD_SAMPLE_SIZE,
    BINARY_ARTIFACT_EXTENSIONS,
    MODULES_YAML,
    _modules_yaml_added_paths,
    _ScopeGuardrailResult,
    _vendored_dep_roots,
    log,
)
from .validation_baseline import (  # noqa: F401 - re-exported
    BaselineGateMixin,
    classify_baseline_verdict,
)
from .validation_cleanup import (
    _STANDARD_CONFIG_FILES,
    ValidationCleanupMixin,
    _full_file_diff,
    _is_missing_context_reason,
    _spec_command_implies_path,
    _spec_names_path,
)
from .validation_scope_escalation import (
    _operator_escalation_resolution,
    _OperatorResolution,
    _spawn_scope_split_tickets,
)

# The managed repo's per-repo settings file.  Unlike the standard config
# files auto-reverted by ``_revert_standard_configs`` (in
# validation_cleanup.py), this one is frequently IN scope for a ticket
# (the mill actively steers agents to edit it — e.g. to declare
# ``extra_sandbox_packages``), so it never reaches the out-of-scope
# auto-revert path.  The write-path guard below validates it and detects
# clobbered keys against the whole changed set instead.
_REPO_SETTINGS_FILE = ".robotsix-mill/config.yaml"


# --- stray-file gate ------------------------------------------------------
# The implementer's own runtime state (the structured summary/memory JSON
# envelope) occasionally leaks into the cloned working tree and from there
# into the PR diff.  Live: robotsix-website PR #232 (2026-11-19) shipped a
# root-level file literally named ``none`` carrying the implementer's
# summary/memory JSON; code review had to block on it.  The existing scope
# guardrail cannot catch this: it judges changed files against the
# ticket's file_map and can bless an out-of-scope file via LLM
# scope-triage EXPAND — it never checks that the diff contains NOTHING
# extra.  The deterministic gate below compares every file the branch
# ADDS against the union of (a) the ticket scope and (b) the
# generated-artifact allowlist; anything else is a hard failure.  These
# constants are the (b) allowlist and the backstop signatures that hold
# even when the allowlist changes.

# Basenames of generated artifacts an implement pass is expected to add
# without the spec naming them (lockfiles, changelog / release manifests).
# Matched on basename so sub-project lockfiles (``web/package-lock.json``)
# count too.  Kept deliberately narrow: an over-broad allowlist would
# defeat the gate's whole purpose.
_STRAY_FILE_GENERATED_ARTIFACTS: frozenset[str] = frozenset(
    {
        # lockfiles
        "uv.lock",
        "poetry.lock",
        "pdm.lock",
        "Cargo.lock",
        "Gemfile.lock",
        "package-lock.json",
        "yarn.lock",
        "pnpm-lock.yaml",
        "bun.lock",
        "bun.lockb",
        "npm-shrinkwrap.json",
        "composer.lock",
        "go.sum",
        "flake.lock",
        "Pipfile.lock",
        "requirements.lock",
        # changelog / release manifests
        "CHANGELOG.md",
        ".release-please-manifest.json",
        # mill doc-agent run-report byproduct: written into the repo
        # working tree on every documentation run; treat as generated
        # state, never as an unclaimed/stray repo file.
        "_doc_result.json",
    }
)

# Keys of the implement agent's structured-output envelope.  A new file
# whose content carries several of these together is mill workflow state,
# not repo work: a legit file containing ONE of them is common, but
# several distinct ones together is the state blob (the ``none`` leak
# above) — and it stays a state blob even if a path-based allowlist entry
# would have covered it.
_IMPLEMENT_STATE_ENVELOPE_KEYS: frozenset[str] = frozenset(
    {
        "summary",
        "updated_memory",
        "reference_files",
        "conversation_state",
        "new_messages",
        "no_change_needed",
        "no_change_rationale",
        "deferred_spec_items",
        "deferred_verification_items",
    }
)
_MIN_ENVELOPE_KEY_MATCHES = 3

# Root-level file names that are known mill-state leak shapes (the
# observed ``none``), flagged on name alone.
_STRAY_ROOT_ODD_NAMES: frozenset[str] = frozenset({"none"})

# Drafting fast-path sources that propose deterministic checks / remediations
# in the mill's own stage code (the triage_boilerplate / audit scanner passes
# that file "add a check in ci_fix that …" / "verify X before auto-approving"
# drafts).  Such a draft names a *behaviour*, not a file path, so the refine
# fast-path writes an empty ``file_map.json`` and the implementer's NEW stage
# source module (plus its ``tests/`` mirror) lands outside the ticket scope —
# the stray-file gate then BLOCKs a fully-automatable proposal for human
# review.  The stray gate blesses a new ``src/robotsix_mill/stages/**`` module
# on these tickets (see ``_is_deterministic_check_ticket`` below).
_STRAY_FILE_DRAFTING_SOURCES: frozenset[str] = frozenset(
    {
        "triage_boilerplate",
        "audit",
        "ci",
        "survey",
        "test_gap",
        "agent_check",
        "bc_check",
        "completeness_check",
        "copy_paste",
        "config_standard",
        "module_curator",
    }
)

# Upper bound for reading an added file to screen it for the envelope:
# state blobs are a few KB; nothing larger needs the scan.
_STRAY_CONTENT_SCAN_MAX_BYTES = 64 * 1024


# --- natural-deliverable auto-accept (stray-file gate) --------------------
# The gate exists to catch leaked mill state and unrelated junk, not the
# ticket's own work — but it twice refused files that WERE the ticket's
# deliverables (robotsix-github-workflows 2d27: a script the spec
# explicitly prescribed, "mirroring the existing
# scripts/check_workflow_rules.py pattern"; 461c: a test companion the
# repo's pytest config auto-discovers) and stranded the tickets in BLOCKED
# until a human folded the files into scope.  When an added file beyond
# the extracted scope is obviously the ticket's own deliverable, the gate
# auto-accepts it as in-scope (step-event notice, no blocked transition)
# and CI/review gates correctness as usual.  Two deterministic categories,
# both still swept by the envelope backstop below:
#
# - a pytest-discovered test companion whose name derives from a feature
#   named in the ticket title/body;
# - a non-test deliverable whose stem names the ticket's words AND whose
#   directory is cited by a sibling path in the spec body (the "mirroring
#   the existing scripts/check_workflow_rules.py pattern" shape).

# A stem token of this length alone (found in the ticket title/body text)
# is specific enough to tie an added file's name to the ticket; shorter
# tokens must co-occur before they prove anything.
_NATURAL_TOKEN_LONG = 6
_NATURAL_TOKEN_MIN = 3
_NATURAL_TOKEN_SHORT_COUNT = 2

# Token delimiter for a deliverable stem (``check-reusable-input-
# staleness`` → ``check`` / ``reusable`` / ``input`` / ``staleness``).
_STEM_TOKEN_RE = re.compile(r"[^A-Za-z0-9]+")

# The spec-cited sibling-path shape: a relative path with a directory
# component and an extension (``scripts/check_workflow_rules.py``).  The
# ``(?<![\w/])`` guard keeps ``xscripts/foo.py`` from being read as a
# citation of ``scripts/foo.py``.
_SPEC_SIBLING_PATH_RE = re.compile(
    r"(?<![\w/])((?:[\w.-]+/)+[\w.-]+\.[A-Za-z0-9]{1,8})\b"
)

# pytest's built-in ``python_files`` globs, used when the repo's own
# pytest config (``pyproject.toml`` / ``pytest.ini`` / ``tox.ini`` /
# ``setup.cfg``) does not set ``python_files``.  Deliberately NOT the
# hyphenated ``test-*.py``: that convention only works when the repo's
# config declares it (auto-accepting a file pytest would never run would
# let it skip the test gate entirely).
_PYTEST_DEFAULT_PYTHON_FILES: tuple[str, ...] = ("test_*.py", "*_test.py")


def _pytest_python_files(repo_dir: Path) -> tuple[str, ...]:
    """The repo's pytest ``python_files`` globs, or pytest's defaults.

    Reads ``python_files`` from the first pytest config found:
    ``[tool.pytest.ini_options]`` in ``pyproject.toml`` (TOML), else
    ``[pytest]`` / ``[tool:pytest]`` in ``pytest.ini`` / ``tox.ini`` /
    ``setup.cfg`` (INI).  Falls back to pytest's built-in ``test_*.py``
    and ``*_test.py`` when no config sets it.  Best-effort: a parse
    failure yields the defaults — the gate must never crash on a repo's
    config shape.
    """
    pyproject = repo_dir / "pyproject.toml"
    if pyproject.is_file():
        try:
            ini = tomllib.loads(pyproject.read_text(encoding="utf-8"))
            value = (
                ini.get("tool", {})
                .get("pytest", {})
                .get("ini_options", {})
                .get("python_files")
            )
        except Exception:
            value = None
        if isinstance(value, str):
            return tuple(value.split())
        if isinstance(value, list):
            return tuple(str(v).strip() for v in value if str(v).strip())
    for ini_name in ("pytest.ini", "tox.ini", "setup.cfg"):
        path = repo_dir / ini_name
        if not path.is_file():
            continue
        try:
            parser = configparser.ConfigParser()
            parser.read(path, encoding="utf-8")
        except Exception as exc:
            log.warning(
                "stray-file gate: could not parse pytest config %s (using "
                "defaults): %s",
                ini_name,
                exc,
            )
            continue
        for section in ("pytest", "tool:pytest"):
            if parser.has_option(section, "python_files"):
                return tuple(parser.get(section, "python_files").split())
    return _PYTEST_DEFAULT_PYTHON_FILES


def _test_stem(name: str) -> str:
    """The feature stem of a pytest-discoverable test filename.

    ``test-check-reusable-input-staleness.py`` →
    ``check-reusable-input-staleness``; ``reusable_input_staleness_test.py``
    → ``reusable_input_staleness``; ``test.py`` → ``""`` (no feature).  A
    non-test name is returned unchanged; the token check then decides.
    """
    body = name.removesuffix(".py")
    if body == "test":
        return ""
    for prefix in ("test_", "test-"):
        if body.startswith(prefix) and len(body) > len(prefix):
            return body[len(prefix) :]
    if body.startswith("test") and len(body) > 4:
        return body[4:]
    if body.endswith("_test") and len(body) > 5:
        return body[:-5]
    return body


def _name_features_ticket(title: str, spec: str, stem: str) -> bool:
    """True when *stem*'s tokens are named in the ticket title/body.

    Deterministic proxy for "the file's name derives from a feature named
    in the ticket title/body": split the stem into tokens and require
    either one long token (>= :data:`_NATURAL_TOKEN_LONG` chars) or at
    least :data:`_NATURAL_TOKEN_SHORT_COUNT` shorter ones (each >=
    :data:`_NATURAL_TOKEN_MIN` chars) to appear in the lowercased
    ``title + spec`` text.  Substring matching (not word-boundary) so
    singular/plural and derivational variants count ("input" in "inputs",
    "scan" in "scanner").
    """
    if not stem:
        return False
    tokens = [t for t in _STEM_TOKEN_RE.split(stem) if len(t) >= _NATURAL_TOKEN_MIN]
    if not tokens:
        return False
    haystack = f"{title} {spec}".lower()
    present = [t for t in dict.fromkeys(tokens) if t in haystack]
    if not present:
        return False
    return any(len(t) >= _NATURAL_TOKEN_LONG for t in present) or (
        len(present) >= _NATURAL_TOKEN_SHORT_COUNT
    )


def _is_test_companion(
    pytest_files: tuple[str, ...], title: str, spec: str, path: str
) -> bool:
    """True when *path* is a pytest-discovered test companion of the ticket.

    The file must (a) match a ``python_files`` glob the repo's own pytest
    config auto-discovers and (b) derive its name from a feature named in
    the ticket title/body — the ``test-<feature>.py`` /
    ``<feature>_test.py`` sibling an implementer naturally adds beside the
    deliverable.  The name check keeps this from blessing an arbitrary
    pytest-discoverable file.
    """
    name = path.rsplit("/", 1)[-1]
    if not name.endswith(".py"):
        return False
    if not any(fnmatch.fnmatch(name, pat) for pat in pytest_files):
        return False
    return _name_features_ticket(title, spec, _test_stem(name))


def _is_spec_prescribed_deliverable(title: str, spec: str, path: str) -> bool:
    """True when the ticket *spec* prescribes *path* without naming it exactly.

    Deterministic proxy for "the primary deliverable the ticket body
    itself prescribes or describes": the spec must cite a SIBLING file in
    the added file's directory (2d27's spec anchored the new
    ``scripts/check_reusable_input_staleness.py`` by "mirroring the
    existing scripts/check_workflow_rules.py pattern"), and the added
    file's stem must feature tokens named in the ticket title/body.  The
    sibling citation is the anchor that keeps this from blessing an
    arbitrary file — the ticket must point at the file's directory.
    """
    if not spec or "/" not in path:
        return False
    target_dir = posixpath.dirname(path)
    if not target_dir:
        return False
    cited_dirs = {posixpath.dirname(m) for m in _SPEC_SIBLING_PATH_RE.findall(spec)}
    if target_dir not in cited_dirs:
        return False
    stem = path.rsplit("/", 1)[-1].removesuffix(".py")
    return _name_features_ticket(title, spec, stem)


def _is_natural_deliverable(
    pytest_files: tuple[str, ...], title: str, spec: str, path: str
) -> bool:
    """True when *path* is obviously the ticket's own deliverable.

    Either a pytest-discovered test companion named after a ticket
    feature, or a non-test deliverable the ticket body prescribes or
    describes.  Runs inside the stray-file gate for files beyond the
    extracted scope; the envelope backstop still sweeps them, so a leaked
    state blob can never ride in as a "deliverable".
    """
    return _is_test_companion(pytest_files, title, spec, path) or (
        _is_spec_prescribed_deliverable(title, spec, path)
    )


def _is_mill_stage_source_module(path: str) -> bool:
    """True when *path* is a Python source module in the mill's own stage tree.

    Covers a module directly under ``src/robotsix_mill/stages/`` (e.g.
    ``ci_fix_diagnosis.py``) or inside a stage subpackage (``refine/
    _pinned_dep_capability.py``, ``implement/modules_claim.py``), plus the
    ``tests/stages/`` mirror.  This is exactly the shape a deterministic
    check/remediation proposal's implementer ADDS when the draft names a
    behaviour rather than a path.
    """
    return (
        path.startswith(("src/robotsix_mill/stages/", "tests/stages/"))
    ) and path.endswith(".py")


def _is_deterministic_check_ticket(ticket: Ticket, spec: str) -> bool:
    """True when *ticket* is a deterministic-check/remediation proposal in the
    mill's own stage code — the drafting fast-path pattern.

    A draft from a drafting/audit fast-path source (``triage_boilerplate``,
    ``audit``, ``ci``, the scanner auto-approve sources) is the canonical
    case.  As a fallback, a draft that names the mill stage tree verbatim is
    also treated as one.  This stays a deterministic proxy: the actual
    NEW stage module check is ``_is_mill_stage_source_module`` in the gate.
    """
    source = str(getattr(ticket, "source", "") or "")
    if source in _STRAY_FILE_DRAFTING_SOURCES:
        return True
    text = f"{getattr(ticket, 'title', '') or ''}\n\n{spec}".lower()
    return "src/robotsix_mill/stages" in text


def _is_test_gap_ticket(ticket: Ticket, spec: str) -> bool:
    """True when *ticket* is a ``test_gap``-source (or test-adding) proposal.

    A ``test_gap`` draft prescribes ADDING unit tests but cannot
    pre-enumerate the exact test path the implementer will write (the
    extraction strategy decides the module/test layout), so a net-new test
    file is the deliverable, not a stray.  The ``source`` field is the
    canonical signal; the narrow body-name fallback catches a hand-filed
    "add tests for X" ticket that never passed through the ``test_gap``
    runner.
    """
    if str(getattr(ticket, "source", "") or "") == "test_gap":
        return True
    text = f"{getattr(ticket, 'title', '') or ''}\n\n{spec}".lower()
    return (
        "add unit test" in text
        or "add test coverage" in text
        or "write a test" in text
        or "add tests for" in text
    )


def _is_test_gap_deliverable(path: str) -> bool:
    """True when *path* is a test file a ``test_gap`` proposal would write.

    Deterministic proxy for "a net-new test deliverable": the path lives
    under the repo's ``tests/`` tree, or its basename carries a test-file
    shape (``test_*`` prefix, or a ``.test.js`` / ``.spec.js``-style
    suffix).  Named strictly on shape so an unrelated stray can never ride
    in as a "test"; the envelope backstop below still sweeps a test-shaped
    file whose content carries the mill-state envelope.
    """
    name = path.rsplit("/", 1)[-1]
    return (
        path.startswith("tests/")
        or name.startswith("test_")
        or name.endswith(
            (
                ".test.js",
                ".test.ts",
                ".test.tsx",
                ".test.jsx",
                ".test.mjs",
                ".test.cjs",
                ".spec.js",
                ".spec.ts",
                ".spec.tsx",
            )
        )
    )


class ValidationMixin(BaselineGateMixin, ValidationCleanupMixin, _ImplementStageBase):
    """Pre-agent gating and scope enforcement for :class:`ImplementStage`."""

    @classmethod
    def _run_scope_guardrail(
        cls,
        ctx: StageContext,
        ticket: Ticket,
        repo_dir: Path,
        branch: str,
        summary: str,
        ref_files: list[str] | None,
        file_map: set[str] | None,
        settings,
        spec: str,
        current_feedback: str | None,
    ) -> _ScopeGuardrailResult:
        """Check every changed file against the ticket's file_map.

        When ``scope_triage_enabled`` is True an LLM classifier
        decides whether out-of-scope changes are legitimate expansions,
        scope creep (REJECT), or ambiguous (ESCALATE).  Otherwise any
        out-of-scope file immediately blocks the ticket.
        """
        target = target_branch_for(settings, ctx.repo_config)
        changed = git_ops.introduced_files(repo_dir, target)

        # --- repo-settings write-path guard ---
        # Runs early and unconditionally on the FULL changed set: the
        # per-repo settings file is usually in scope (in file_map), so it
        # never appears in out_of_scope — keying off scope would miss it.
        # Blocks a malformed/wrong-typed file or a rewrite that clobbers
        # pre-existing keys, before either the empty-file_map or
        # scope-violation branches below.
        repo_settings_block = cls._guard_repo_settings_file(
            ctx, ticket, repo_dir, branch, summary, ref_files, changed, spec, target
        )
        if repo_settings_block is not None:
            return repo_settings_block

        if not file_map:
            # Even with no file_map to enforce, the deterministic stray
            # gate still runs: an empty file_map is exactly the state in
            # which the implementer's leaked state file sails through with
            # zero scope checks.  Strays here are judged against the spec
            # body and the generated-artifact allowlist only.
            stray_skip = cls._run_stray_file_gate(
                ctx,
                ticket,
                repo_dir,
                branch,
                summary,
                ref_files,
                file_map,
                spec,
                target,
                [],
                current_feedback,
            )
            if stray_skip is not None:
                return stray_skip
            return _ScopeGuardrailResult(
                action="skip_iteration",
                file_map=file_map,
                feedback=current_feedback,
            )

        # Directory entries in the file_map (trailing "/") cover every
        # file under them. Without this, a map entry like ".deps/" never
        # matches the individual ".deps/<pkg>/..." paths and a directory
        # removal floods the scope check (live case: auto-mail 6624, 118
        # "out-of-scope" files that WERE the ticket's deliverable).
        # --- spec-cited file auto-inclusion ---
        # The refine stage's file_map.json can under-enumerate: a spec whose
        # body explicitly names a file (in a Suggested-fix block or an inline
        # file_map enumeration) but omits it from file_map.json makes that
        # in-scope file look out-of-scope.  Each such file then triggers a
        # needless scope-triage EXPAND, and after the per-ticket EXPAND cap
        # the parent is force-split into a child even though its work is
        # entirely in scope.  Fold any changed file whose path is named
        # verbatim in the spec body into the file_map before the diff, so it
        # never reaches scope-triage.  Reuses the same substring test as the
        # standard-config auto-revert guard: these are distinctive paths, and
        # biasing toward "in scope" for a spec-cited file is exactly the
        # intent (a false positive costs nothing; a false negative splits an
        # in-scope ticket).
        # A file the spec implies via a mechanical command ("run `uv lock`"
        # → uv.lock, "npm install" → package-lock.json) is cited the same way.
        spec_cited = {
            f
            for f in changed
            if f not in file_map
            and (_spec_names_path(spec, f) or _spec_command_implies_path(spec, f))
        }
        if spec_cited:
            file_map |= spec_cited
            log.info(
                "%s: scope auto-EXPAND — %d spec-cited file(s) folded into "
                "file_map: %s",
                ticket.id,
                len(spec_cited),
                ", ".join(sorted(spec_cited)),
            )
            ctx.service.add_step_event(
                ticket.id,
                "scope-triage auto-EXPAND: "
                + ", ".join(f"`{f}`" for f in sorted(spec_cited))
                + " cited in the spec body — in-scope, not scope creep",
            )

        dir_prefixes = tuple(e for e in file_map if e.endswith("/"))
        out_of_scope = [
            f
            for f in changed
            if f not in file_map and not f.startswith(dir_prefixes or ("\0",))
        ]
        if not out_of_scope:
            log.info(
                "%s: scope check passed — %d file(s) changed, "
                "all in file_map (%d allowed)",
                ticket.id,
                len(changed),
                len(file_map),
            )
            return _ScopeGuardrailResult(
                action="skip_iteration",
                file_map=file_map,
                feedback=current_feedback,
            )

        # --- deterministic auto-EXPAND for docs/modules.yaml re-pathing ---
        # A package-split/move refactor MUST re-path the moved files in
        # docs/modules.yaml (CI enforces it). When that diff only re-paths
        # entries whose target files are ALREADY in the file_map, the edit
        # is a mechanical consequence of an in-scope move — auto-add it so
        # we neither ESCALATE nor pay for an LLM round-trip. When the diff
        # registers NEW paths that are NOT in the file_map (an unrelated
        # new module), leave it out_of_scope so it is still flagged.
        if MODULES_YAML in out_of_scope:
            added = _modules_yaml_added_paths(repo_dir, target)
            if added and added <= file_map:
                file_map.add(MODULES_YAML)
                out_of_scope = [f for f in out_of_scope if f != MODULES_YAML]
                log.info(
                    "%s: auto-EXPAND docs/modules.yaml — re-paths only "
                    "in-scope modules (%d added path(s), all in file_map)",
                    ticket.id,
                    len(added),
                )
                ctx.service.add_step_event(
                    ticket.id,
                    "scope-triage auto-EXPAND: `docs/modules.yaml` re-paths "
                    "only in-scope modules — registry sync, not scope creep",
                )
                if not out_of_scope:
                    return _ScopeGuardrailResult(
                        action="skip_iteration",
                        file_map=file_map,
                        feedback=current_feedback,
                    )
            # When ``added`` is empty (e.g. a deletion-only diff that
            # removes paths but adds none), do NOT auto-EXPAND — let it
            # fall through to the existing scope-triage LLM, which is no
            # worse than today.

        log.warning(
            "%s: scope violation — %d out-of-scope file(s): %s",
            ticket.id,
            len(out_of_scope),
            ", ".join(out_of_scope),
        )

        # --- binary-artifact auto-cleanup ---
        out_of_scope, binary_skip = cls._clean_binary_artifacts(
            ctx, ticket, repo_dir, target, out_of_scope, file_map, current_feedback
        )
        if binary_skip is not None:
            return binary_skip

        # --- vendored-dep install-directory auto-exclusion ---
        out_of_scope, vendor_skip = cls._filter_vendored_deps(
            ctx, ticket, repo_dir, target, out_of_scope, file_map, current_feedback
        )
        if vendor_skip is not None:
            return vendor_skip

        # --- standard config-file auto-revert ---
        # The agent occasionally regenerates repo scaffolding files
        # (.pre-commit-config.yaml, docker-compose.yml, mkdocs.yml)
        # that are inherited from the default branch and not part of
        # the ticket's scope.  Revert them to origin/<target> so they
        # don't block deliver or downstream CI footprint checks.
        out_of_scope, stdcfg_skip = cls._revert_standard_configs(
            ctx,
            ticket,
            repo_dir,
            target,
            out_of_scope,
            file_map,
            current_feedback,
            spec,
        )
        if stdcfg_skip is not None:
            return stdcfg_skip

        # --- flood guard (deterministic prompt-size cap) ---
        # When an implement pass leaves an abnormally large out-of-scope
        # TEXT tree (a build-artifact flood the binary detector misses —
        # node_modules/, dist/, generated sources, sourcemaps, minified
        # JS/CSS), do NOT build per-file diffs or call the scope-triage
        # LLM: its prompt would balloon to thousands of diff summaries,
        # overflow the context window, and fall through to auto-ESCALATE.
        # Skip the LLM entirely (zero tokens) and BLOCK deterministically
        # for human review. Fires before the scope_triage_enabled check so
        # the disabled path (which also joins the whole list) can't flood.
        # Non-destructive — files are left for human inspection (matches
        # the ESCALATE path).
        # Count only files this branch INTRODUCED. A build-artifact flood is
        # thousands of new paths (node_modules/, dist/, generated sources); a
        # wide refactor is edits to files that already existed. Counting both
        # alike made the guard reject exactly the changes that are most
        # tedious to do by hand — live on 2026-08-07 it blocked a
        # default-account removal touching 79 files (config schema, docs, CLI,
        # every call site) and a mypy-gate promotion touching 71, both
        # correctly scoped and neither containing a single artifact.
        #
        # The prompt-size concern that motivated the cap is kept as a separate,
        # much higher ceiling below: a refactor big enough to overflow the
        # triage prompt is still worth stopping, just not at 50 files.
        pre_existing = git_ops.tracked_paths_at(repo_dir, f"origin/{target}")
        # An empty set means ls-tree failed, not that the tree is empty —
        # fall back to counting everything rather than silently disarming.
        introduced = (
            [f for f in out_of_scope if f not in pre_existing]
            if pre_existing
            else list(out_of_scope)
        )
        flood_count = len(introduced)
        hard_ceiling = settings.scope_triage_hard_max_files
        over_ceiling = bool(hard_ceiling) and len(out_of_scope) > hard_ceiling
        if (
            settings.scope_triage_max_files
            and flood_count > settings.scope_triage_max_files
        ) or over_ceiling:
            counted = out_of_scope if over_ceiling else introduced
            ordered = sorted(counted)
            sample = ordered[:_FLOOD_SAMPLE_SIZE]
            sample_str = ", ".join(f"`{f}`" for f in sample)
            remaining = len(ordered) - len(sample)
            if remaining > 0:
                sample_str += f", … (+{remaining} more)"
            if over_ceiling:
                message = (
                    f"scope-triage flood guard: {len(out_of_scope)} out-of-scope "
                    f"text file(s) exceed the hard ceiling of {hard_ceiling} — "
                    "too many to summarise for the scope-triage LLM without "
                    "overflowing its context. Skipped the LLM and BLOCKED for "
                    f"human review. Sample: {sample_str}"
                )
            else:
                message = (
                    f"scope-triage flood guard: {flood_count} NEWLY ADDED "
                    f"out-of-scope text file(s) exceed cap of "
                    f"{settings.scope_triage_max_files} — likely a "
                    f"build-artifact flood. ({len(out_of_scope)} out-of-scope "
                    f"files total; the rest already existed on "
                    f"origin/{target}.) Skipped the scope-triage LLM and "
                    f"BLOCKED for human review. Sample: {sample_str}"
                )
            log.warning("%s: %s", ticket.id, message)
            ctx.service.add_step_event(ticket.id, message)
            cls._finalize(
                ctx,
                ticket,
                repo_dir,
                branch,
                message,
                ok=False,
                reference_files=ref_files,
                extra_roots=None,
            )
            return _ScopeGuardrailResult(
                action="return",
                outcome=Outcome(State.BLOCKED, message),
            )

        # --- stray-file gate (deterministic, after the cleanup layers) ---
        # Runs after the binary/vendored/standard-config cleanup so those
        # layers keep owning their categories (and after the flood guard,
        # which owns prompt-sized floods), and BEFORE any LLM so a
        # scope-triage EXPAND can never bless a leaked state file back
        # into the ticket.  ``out_of_scope`` is filtered in place: a
        # deleted state file is no longer out-of-scope (or anything) —
        # telling the flow about it would send the scope-triage LLM a
        # path that no longer exists.
        stray_skip = cls._run_stray_file_gate(
            ctx,
            ticket,
            repo_dir,
            branch,
            summary,
            ref_files,
            file_map,
            spec,
            target,
            out_of_scope,
            current_feedback,
        )
        if stray_skip is not None:
            return stray_skip
        if not out_of_scope:
            log.info(
                "%s: stray-file gate cleaned every out-of-scope file — "
                "proceeding without scope-triage",
                ticket.id,
            )
            return _ScopeGuardrailResult(
                action="skip_iteration",
                file_map=file_map,
                feedback=current_feedback,
            )

        if not settings.scope_triage_enabled:
            cls._finalize(
                ctx,
                ticket,
                repo_dir,
                branch,
                summary,
                ok=False,
                reference_files=ref_files,
                extra_roots=None,
            )
            return _ScopeGuardrailResult(
                action="return",
                outcome=Outcome(
                    State.BLOCKED,
                    f"scope violation: {len(out_of_scope)} file(s) "
                    f"outside ticket scope — "
                    f"{', '.join(out_of_scope)}",
                ),
            )

        # --- scope-triage enabled path ---
        return cls._run_scope_triage_classification(
            ctx,
            ticket,
            repo_dir,
            branch,
            summary,
            ref_files,
            target,
            settings,
            spec,
            out_of_scope,
            file_map,
            changed,
        )

    @classmethod
    def _run_stray_file_gate(
        cls,
        ctx: StageContext,
        ticket: Ticket,
        repo_dir: Path,
        branch: str,
        summary: str,
        ref_files: list[str] | None,
        file_map: set[str] | None,
        spec: str,
        target: str,
        out_of_scope: list[str],
        current_feedback: str | None,
    ) -> _ScopeGuardrailResult | None:
        """Deterministically reject added files nothing in the ticket asked for.

        The scope guardrail judges changed files against the ticket's
        file_map and can bless an out-of-scope file via LLM scope-triage
        EXPAND, and skips entirely when the file_map is empty — neither
        catches the implementer's own runtime state leaking into the tree
        and then into the PR diff (robotsix-website PR #232 shipped an
        accidental root-level file named ``none`` with the implementer's
        summary/memory JSON).  This gate runs before any LLM and is fully
        deterministic: every file the branch ADDS must be covered by the
        ticket scope (the caller's already-folded ``file_map`` — directory
        prefixes included — plus spec citations) or the
        generated-artifact allowlist.

        Handling of a stray:

        - a file matching the mill-state signature (a root-level odd name
          such as ``none``, or content carrying the implement JSON
          envelope — the envelope check runs across the added set OUTSIDE
          the ticket scope, so a path-based allowlist entry cannot shield
          it, while a file the scope covers is never deleted: its
          envelope-like content is legitimate work quoting those generic
          keys) is deleted from the working tree/index and re-verified: it
          is mill state, never the ticket's work, and the deletion lands
          in this pass's finalize commit;
        - any other stray blocks the ticket for human review (resumable
          BLOCKED) — never delivered, never silently reverted.

        ``out_of_scope`` is filtered in place: paths the gate deleted are
        removed from it so the downstream flood guard / scope-triage never
        see a file that no longer exists.  Returns ``None`` to continue,
        or a guardrail result that must be returned immediately.
        """
        added = cls._collect_added_files(repo_dir, target)
        if not added:
            return None

        allowed = set(file_map or ())
        dir_prefixes = tuple(e for e in allowed if e.endswith("/"))

        def _is_scope_covered(path: str) -> bool:
            # The ticket scope: the caller's already-folded file_map
            # (directory prefixes included) plus spec citations.  These
            # files are the ticket's actual deliverable — the envelope
            # backstop below must never delete them (see its comment).
            if path in allowed or path.startswith(dir_prefixes or ("\0",)):
                return True
            return _spec_names_path(spec, path) or _spec_command_implies_path(
                spec, path
            )

        def _is_allowed(path: str) -> bool:
            if _is_scope_covered(path):
                return True
            # Only the generated-artifact allowlist remains: an allowlisted
            # file (e.g. a lockfile) created by a pass that the spec never
            # cited is fine on NAME alone — but see the envelope backstop.
            return path.rsplit("/", 1)[-1] in _STRAY_FILE_GENERATED_ARTIFACTS

        # Vendored-dependency install dirs are auto-excluded by the scope
        # guardrail before this gate runs; they stay on disk (untracked)
        # and must not count as strays here either.
        vendored = set(_vendored_dep_roots(repo_dir, added, target))

        # Natural deliverables: files beyond the extracted scope that are
        # obviously the ticket's own work — a pytest-discovered test
        # companion named after a ticket feature, or a non-test deliverable
        # the ticket body prescribes/describes (see
        # ``_is_natural_deliverable``).  A ``test_gap``-source ticket adds
        # the same way but can never pre-enumerate the exact test path its
        # implementer will write, so ANY net-new test-shaped file
        # (``tests/**``, ``test_*``, ``*.test.js``) is auto-accepted as its
        # deliverable too (see ``_is_test_gap_ticket`` /
        # ``_is_test_gap_deliverable``).  Auto-accepted as in-scope: they
        # neither BLOCK nor reach the scope-triage LLM.  They are still
        # swept by the envelope backstop below, so a leaked state blob can
        # never ride in as a "deliverable".
        pytest_files = _pytest_python_files(repo_dir)
        title = str(getattr(ticket, "title", "") or "")
        natural = [
            f
            for f in added
            if f not in vendored
            and not _is_scope_covered(f)
            and not _is_allowed(f)
            and not cls._is_cleanup_owned_file(repo_dir, f)
            and (
                _is_natural_deliverable(pytest_files, title, spec, f)
                or (_is_test_gap_ticket(ticket, spec) and _is_test_gap_deliverable(f))
            )
        ]
        natural_set = set(natural)
        strays = [
            f
            for f in added
            if f not in vendored
            and not _is_allowed(f)
            and not cls._is_cleanup_owned_file(repo_dir, f)
            and f not in natural_set
        ]
        # Generated artifacts blessed on name alone (the allowlist): the
        # gate already decided they are fine, so drop them from
        # ``out_of_scope`` too — otherwise they linger and the downstream
        # scope-triage LLM gets told "scope violation: _doc_result.json"
        # even though the gate accepted it.  The envelope backstop below
        # still deletes an allowlisted file whose content carries the
        # mill-state envelope.
        allowlisted = [
            f
            for f in added
            if f not in vendored
            and not _is_scope_covered(f)
            and _is_allowed(f)
            and not cls._is_cleanup_owned_file(repo_dir, f)
            and f not in natural_set
        ]

        # Deterministic-check/remediation proposals in a mill stage
        # (``_is_deterministic_check_ticket``) describe a behaviour, not a
        # path, so the refine fast-path writes an empty file_map and the
        # implementer's NEW stage source module (plus its tests/ mirror)
        # lands outside the ticket scope — the empty scope guardrail would
        # otherwise BLOCK a fully-automatable proposal for human review.
        # Bless such a module: it IS the ticket's deliverable.  The
        # envelope backstop below still sweeps a blessed path whose content
        # carries the mill-state envelope, so a leaked state blob can never
        # ride in as a "stage module".
        blessed = [
            f
            for f in added
            if f not in vendored
            and not _is_scope_covered(f)
            and not _is_allowed(f)
            and not cls._is_cleanup_owned_file(repo_dir, f)
            and f not in natural_set
            and _is_mill_stage_source_module(f)
            and _is_deterministic_check_ticket(ticket, spec)
        ]
        blessed_set = set(blessed)

        # Backstop sweep over the added set: a file whose content carries
        # the implement envelope is deleted even when a generated-artifact
        # allowlist entry (or nothing at all) covered it.  Scope-covered
        # files (file_map + spec citations) are EXCLUDED from this sweep:
        # the gate runs before any scope-triage LLM, so a scope-covered
        # file can never have been leak-blessed — its envelope-like content
        # is genuine work merely quoting those generic keys (a conversation
        # schema, a doc describing the mill's own envelope), and deleting
        # it would silently drop a real deliverable.  An allowlisted file
        # named like a generated artifact is a different matter: the pass
        # never cited it, so envelope-carrying content there IS the leak.
        envelope_hits = [
            f
            for f in added
            if not _is_scope_covered(f)
            and cls._file_matches_mill_state_envelope(repo_dir, f)
        ]
        to_delete = sorted(
            set(envelope_hits)
            | {f for f in strays if cls._is_root_odd_named(repo_dir, f)}
        )
        blocked = [f for f in strays if f not in to_delete and f not in blessed_set]

        # The paths the gate clears — deleted state files and auto-accepted
        # deliverables — are no longer out-of-scope: drop them so the
        # downstream flood guard / scope-triage LLM never sees a path that
        # no longer exists or was already folded into scope by this gate.
        deleted_set = set(to_delete)
        natural_kept = [f for f in natural if f not in deleted_set]
        deferred = deleted_set | set(natural_kept) | set(allowlisted) | set(blessed)
        out_of_scope[:] = [f for f in out_of_scope if f not in deferred]

        if natural_kept:
            ctx.service.add_step_event(
                ticket.id,
                "stray-file gate: auto-accepted as in-scope "
                f"{len(natural_kept)} natural deliverable(s): "
                + ", ".join(f"`{p}`" for p in sorted(natural_kept))
                + " — CI/review gates them as usual",
            )
            log.info(
                "%s: stray-file gate auto-accepted %d natural deliverable(s): %s",
                ticket.id,
                len(natural_kept),
                ", ".join(sorted(natural_kept)),
            )

        if blessed:
            ctx.service.add_step_event(
                ticket.id,
                "stray-file gate: auto-accepted as in-scope "
                f"{len(blessed)} deterministic-check stage module(s): "
                + ", ".join(f"`{p}`" for p in sorted(blessed))
                + " — mill-stage source module for a drafting fast-path "
                "proposal; envelope backstop still applies",
            )
            log.info(
                "%s: stray-file gate auto-accepted %d stage module(s): %s",
                ticket.id,
                len(blessed),
                ", ".join(sorted(blessed)),
            )

        if not to_delete and not blocked:
            return None

        removed: list[str] = []
        for p in to_delete:
            if cls._delete_stray(repo_dir, p):
                removed.append(p)
            else:
                log.error("%s: stray-file gate could not delete %s", ticket.id, p)
        if removed:
            ctx.service.add_step_event(
                ticket.id,
                f"stray-file gate: deleted {len(removed)} mill workflow-state "
                "file(s) leaked into the working tree: "
                + ", ".join(f"`{p}`" for p in removed),
            )
            log.warning(
                "%s: stray-file gate deleted %d mill workflow-state file(s): %s",
                ticket.id,
                len(removed),
                ", ".join(sorted(removed)),
            )
        # Re-verify: a state file that survived deletion blocks for review.
        leftovers = [p for p in to_delete if p not in removed]
        if leftovers:
            return cls._stray_block(
                ctx,
                ticket,
                repo_dir,
                branch,
                summary,
                ref_files,
                "stray-file gate: could not remove mill workflow-state "
                "file(s) from the working tree: "
                + ", ".join(f"`{p}`" for p in leftovers)
                + " — blocking for human review",
            )

        if blocked:
            sample = sorted(blocked)[:_FLOOD_SAMPLE_SIZE]
            sample_str = ", ".join(f"`{p}`" for p in sample)
            if len(blocked) > len(sample):
                sample_str += f", … (+{len(blocked) - len(sample)} more)"
            return cls._stray_block(
                ctx,
                ticket,
                repo_dir,
                branch,
                summary,
                ref_files,
                f"stray-file gate: {len(blocked)} file(s) added by this branch "
                "are in neither the ticket scope nor the generated-artifact "
                f"allowlist: {sample_str}.  Blocking for human review — fold "
                "them into the ticket scope or delete them.",
            )
        return None

    @classmethod
    def _stray_block(
        cls,
        ctx: StageContext,
        ticket: Ticket,
        repo_dir: Path,
        branch: str,
        summary: str,
        ref_files: list[str] | None,
        message: str,
    ) -> _ScopeGuardrailResult:
        """Finalize (ok=False, WIP commit) and return the gate's BLOCK."""
        cls._finalize(
            ctx,
            ticket,
            repo_dir,
            branch,
            message,
            ok=False,
            reference_files=ref_files,
            extra_roots=None,
        )
        return _ScopeGuardrailResult(
            action="return",
            outcome=Outcome(State.BLOCKED, message),
        )

    @classmethod
    def _collect_added_files(cls, repo_dir: Path, target: str) -> list[str]:
        """Every path the branch ADDS relative to its merge base, on disk.

        Union of (order-preserving, deduplicated):

        - ``git diff --name-status --diff-filter=A origin/<target>...HEAD``
          (THREE-dot, vs the merge base) — the ticket's canonical
          base-vs-HEAD added set.  Only paths still present on disk count:
          the deterministic cleanup layers unlink artifacts before this
          gate runs, and a path already gone from the working tree is
          being cleaned, not leaked;
        - ``git diff --name-status --diff-filter=A HEAD`` — staged /
          unstaged additions not yet committed by a prior finalize;
        - ``git ls-files --others --exclude-standard`` — untracked new
          files honouring .gitignore.
        """
        added: list[str] = []
        seen: set[str] = set()

        def _collect(name_status: str) -> None:
            for line in name_status.split("\n"):
                parts = line.split("\t")
                if len(parts) >= 2 and parts[0].startswith("A") and parts[-1]:
                    p = parts[-1]
                    if p not in seen and (repo_dir / p).is_file():
                        seen.add(p)
                        added.append(p)

        for args in (
            [
                "git",
                "-C",
                str(repo_dir),
                "diff",
                "--name-status",
                "--diff-filter=A",
                f"origin/{target}...HEAD",
            ],
            [
                "git",
                "-C",
                str(repo_dir),
                "diff",
                "--name-status",
                "--diff-filter=A",
                "HEAD",
            ],
        ):
            try:
                out = subprocess.run(
                    args, capture_output=True, text=True, check=False
                ).stdout
            except OSError:
                out = ""
            _collect(out)
        try:
            untracked = subprocess.run(
                [
                    "git",
                    "-C",
                    str(repo_dir),
                    "ls-files",
                    "--others",
                    "--exclude-standard",
                ],
                capture_output=True,
                text=True,
                check=False,
            ).stdout
        except OSError:
            untracked = ""
        for line in untracked.split("\n"):
            if line and line not in seen:
                seen.add(line)
                added.append(line)
        return added

    @classmethod
    def _file_matches_mill_state_envelope(cls, repo_dir: Path, path: str) -> bool:
        """True when *path*'s content carries the implement state envelope.

        Reads at most :data:`_STRAY_CONTENT_SCAN_MAX_BYTES` of a file and
        counts how many of the implement envelope's JSON keys appear as
        quoted strings; :data:`_MIN_ENVELOPE_KEY_MATCHES` or more is the
        state-blob signature.  Binary / oversized / missing files cannot
        match.
        """
        file_path = repo_dir / path
        try:
            if not file_path.is_file():
                return False
            if file_path.stat().st_size > _STRAY_CONTENT_SCAN_MAX_BYTES:
                return False
            head = file_path.read_text(encoding="utf-8", errors="replace")[
                :_STRAY_CONTENT_SCAN_MAX_BYTES
            ]
        except OSError:
            return False
        matches = sum(1 for key in _IMPLEMENT_STATE_ENVELOPE_KEYS if f'"{key}"' in head)
        return matches >= _MIN_ENVELOPE_KEY_MATCHES

    @classmethod
    def _is_root_odd_named(cls, repo_dir: Path, path: str) -> bool:
        """True when *path* is a root-level file with a known state-blob name
        (``none``) and is small enough to BE a state blob.
        """
        if "/" in path or path.rsplit("/", 1)[-1] not in _STRAY_ROOT_ODD_NAMES:
            return False
        try:
            return (repo_dir / path).stat().st_size <= _STRAY_CONTENT_SCAN_MAX_BYTES
        except OSError:
            return False

    @classmethod
    def _is_cleanup_owned_file(cls, repo_dir: Path, path: str) -> bool:
        """True when *path* belongs to a deterministic cleanup category.

        These are handled (removed / reverted / excluded) by the scope
        guardrail's cleanup layers, so the stray gate must not re-flag
        them: binary artifacts, repo scaffolding configs, and vendored-dep
        install dirs.  Cheap signals only (extension + null-byte sniff) —
        this runs before the flood guard, so a per-file ``git diff
        --numstat`` for a build-artifact flood would be prohibitively slow.
        """
        name = path.rsplit("/", 1)[-1]
        if name in _STANDARD_CONFIG_FILES:
            return True
        if Path(path).suffix.lower() in BINARY_ARTIFACT_EXTENSIONS:
            return True
        try:
            with (repo_dir / path).open("rb") as fh:
                return b"\x00" in fh.read(8192)
        except OSError:
            return False

    @classmethod
    def _delete_stray(cls, repo_dir: Path, path: str) -> bool:
        """Remove *path* from the working tree and index; True on success.

        A tracked/indexed file is removed with ``git rm -f`` (also stages
        the deletion so this pass's finalize commit drops it from the
        branch); a purely untracked file is simply unlinked.
        """
        tracked = subprocess.run(
            ["git", "-C", str(repo_dir), "ls-files", "--error-unmatch", "--", path],
            capture_output=True,
        )
        if tracked.returncode == 0:
            proc = subprocess.run(
                ["git", "-C", str(repo_dir), "rm", "-f", "--", path],
                capture_output=True,
                text=True,
            )
            return proc.returncode == 0
        try:
            (repo_dir / path).unlink(missing_ok=True)
            return True
        except OSError:
            return False

    @classmethod
    def _guard_repo_settings_file(
        cls,
        ctx: StageContext,
        ticket: Ticket,
        repo_dir: Path,
        branch: str,
        summary: str,
        ref_files: list[str] | None,
        changed: list[str],
        spec: str,
        target: str,
    ) -> _ScopeGuardrailResult | None:
        """Validate a written ``.robotsix-mill/config.yaml`` before deliver.

        Fires only when this pass's *changed* set touched the per-repo
        settings file.  Blocks (ESCALATE/park path — NOT a silent
        auto-revert) when the new content is invalid, or when the edit
        dropped a top-level key the base file had (the classic
        "rewrote the whole file with just my key" clobber).  A key whose
        removal the driving *spec* explicitly names as to-be-dropped is
        permitted (deliberate key deletion); any other key loss fails
        closed.  Returns ``None`` — no interference — when the file is
        valid and drops no unlicensed keys, or when the pass never
        touched it.
        """
        if _REPO_SETTINGS_FILE not in changed:
            return None

        from ...config.repo_settings import (
            dropped_top_level_keys,
            spec_intends_key_removal,
            validate_repo_settings_text,
        )

        # 1. New content from the working tree (absent ⇒ deletion).
        wt_path = repo_dir / ".robotsix-mill" / "config.yaml"
        deleted = not wt_path.is_file()
        new_text = ""
        if not deleted:
            try:
                new_text = wt_path.read_text(encoding="utf-8")
            except OSError:
                new_text = ""

        # 2. Base content via ``git show`` (non-zero exit / error ⇒ the
        #    file is newly added, so base is empty and no keys can drop).
        base_text = ""
        try:
            proc = subprocess.run(
                [
                    "git",
                    "-C",
                    str(repo_dir),
                    "show",
                    f"origin/{target}:{_REPO_SETTINGS_FILE}",
                ],
                capture_output=True,
                text=True,
            )
            if proc.returncode == 0:
                base_text = proc.stdout
        except OSError:
            base_text = ""

        # 3. Validate new content (skip on deletion — nothing to parse).
        problems = [] if deleted else validate_repo_settings_text(new_text)

        # 4. Detect clobbered keys.  A deletion drops EVERY base key, but
        #    ``dropped_top_level_keys`` returns [] when the new side is not
        #    a mapping (empty text) — enumerate the base keys directly for
        #    that case so a deletion of a populated file is caught.
        if deleted:
            try:
                base_data = yaml.safe_load(base_text)
            except yaml.YAMLError:
                base_data = None
            dropped = sorted(base_data.keys()) if isinstance(base_data, dict) else []
        else:
            dropped = dropped_top_level_keys(base_text, new_text)

        # Permit removal of keys the driving spec explicitly names as
        # to-be-dropped (deliberate key deletion); fail closed on any
        # other key loss, which is the accidental wholesale-rewrite
        # clobber this guard exists to catch.
        dropped = [k for k in dropped if not spec_intends_key_removal(spec, k)]

        if not problems and not dropped:
            return None

        # --- block with actionable feedback ---
        parts = [
            (
                f"`{_REPO_SETTINGS_FILE}` guard blocked this change — the "
                "per-repo settings file must stay valid and must not lose keys."
            )
        ]
        if problems:
            parts.append("Invalid content:\n" + "\n".join(f"  - {p}" for p in problems))
        if dropped:
            parts.append(
                "This edit dropped pre-existing top-level key(s): "
                + ", ".join(f"`{k}`" for k in dropped)
                + ". Merge your change into the existing file rather than "
                "replacing it — add your key alongside the existing keys; "
                "do not rewrite the whole file."
            )
        feedback = "\n\n".join(parts)

        log.warning("%s: %s", ticket.id, feedback)
        ctx.service.add_step_event(ticket.id, feedback)
        cls._finalize(
            ctx,
            ticket,
            repo_dir,
            branch,
            feedback,
            ok=False,
            reference_files=ref_files,
            extra_roots=None,
        )
        return _ScopeGuardrailResult(
            action="return",
            outcome=Outcome(State.BLOCKED, feedback),
            feedback=feedback,
        )

    @classmethod
    def _run_scope_triage_classification(
        cls,
        ctx: StageContext,
        ticket: Ticket,
        repo_dir: Path,
        branch: str,
        summary: str,
        ref_files: list[str] | None,
        target: str,
        settings,
        spec: str,
        out_of_scope: list[str],
        file_map: set[str],
        changed: list[str],
    ) -> _ScopeGuardrailResult:
        """Run the scope-triage LLM and route its verdict.

        Builds per-file diff summaries for the out-of-scope files,
        calls the scope-triage agent, and routes EXPAND / REJECT /
        ESCALATE verdicts (including finalization for terminal
        outcomes).
        """
        # --- operator resolution of a previous ESCALATE ---
        # A blocked → ready resume whose note confirms an escalated file
        # is in scope expands it deterministically instead of re-asking
        # the LLM (which only sees the spec and would re-escalate).
        resolution: _OperatorResolution | None = _operator_escalation_resolution(
            ctx.service, ticket.id
        )
        if resolution is not None:
            accepted = resolution.accepted_files()
            granted = [f for f in out_of_scope if f in accepted]
            for f in granted:
                file_map.add(f)
                ctx.service.add_step_event(
                    ticket.id,
                    f"scope-triage: `{f}` accepted by operator note {accepted[f]}",
                )
            if granted:
                log.info(
                    "%s: scope-triage operator-accepted EXPAND: %s",
                    ticket.id,
                    ", ".join(granted),
                )
                out_of_scope = [f for f in out_of_scope if f not in accepted]
                if not out_of_scope:
                    return _ScopeGuardrailResult(
                        action="skip_iteration",
                        file_map=file_map,
                        feedback=None,
                    )

        # --- build per-file diff summaries ---
        diff_summaries: dict[str, str] = {}
        for path in out_of_scope:
            raw = subprocess.run(
                [
                    "git",
                    "-C",
                    str(repo_dir),
                    "diff",
                    f"origin/{target}",
                    "--",
                    path,
                ],
                capture_output=True,
                text=True,
            ).stdout
            if not raw.strip():
                # NEW (untracked) files produce an EMPTY ``git diff`` — the
                # triage agent then sees "no visible content", cannot judge
                # the file, and ESCALATEs to a human. Show the file head
                # instead so the agent gets the same 40-line budget of real
                # content.
                file_path = repo_dir / path
                if file_path.is_file():
                    try:
                        head = file_path.read_text(
                            encoding="utf-8", errors="replace"
                        ).split("\n")[:38]
                        raw = "NEW FILE (untracked — no diff vs base):\n" + "\n".join(
                            head
                        )
                    except OSError:
                        raw = "NEW FILE (untracked — unreadable)"
            lines = raw.split("\n")
            diff_summaries[path] = "\n".join(lines[:40])

        from robotsix_mill.agents import scope_triage as st

        triage_error: str | None = None
        try:
            extra: dict[str, Any] = (
                {"operator_resolution": resolution.render()}
                if resolution is not None
                else {}
            )
            verdict = st.run_scope_triage_agent(
                settings=settings,
                ticket_spec=spec,
                file_map=sorted(file_map),
                out_of_scope_files=out_of_scope,
                diff_summaries=diff_summaries,
                **extra,
            )
            # An ESCALATE blaming the 40-line summary is a context gap, not
            # a scope ambiguity: re-ask ONCE with each file's full diff.
            if verdict.action == "ESCALATE" and _is_missing_context_reason(
                verdict.justification
            ):
                log.info(
                    "%s: scope-triage ESCALATE cited missing context — "
                    "re-asking with full per-file diffs",
                    ticket.id,
                )
                verdict = st.run_scope_triage_agent(
                    settings=settings,
                    ticket_spec=spec,
                    file_map=sorted(file_map),
                    out_of_scope_files=out_of_scope,
                    diff_summaries={
                        p: _full_file_diff(repo_dir, target, p) for p in out_of_scope
                    },
                    full_diffs=True,
                    **extra,
                )
        except Exception as exc:
            from ...runtime.transient_errors import (
                is_model_unavailable_error,
                reraise_if_transient,
            )

            # Infrastructure failures (provider 5xx/429/timeout, a model
            # outage, Claude quota exhaustion, an llmio tier in cooldown
            # with its fallback chain exhausted) say nothing about the
            # ticket's scope: the triage never ran. Let them reach the
            # worker, which retries transients with backoff and PARKS
            # model outages until the quota/cooldown lifts (#3054) —
            # swallowing them here turned each one into a BLOCKED
            # "scope-triage agent error" needing a manual resume (seen
            # 2026-08-29/30). Genuine agent failures (malformed
            # structured output after retries) still fall through to
            # ESCALATE below, since no amount of waiting fixes those.
            reraise_if_transient(exc)
            if is_model_unavailable_error(exc):
                raise
            log.error("%s: scope-triage agent failed: %s", ticket.id, exc)
            triage_error = f"{type(exc).__name__}: {exc}"
            verdict = None  # fall through to ESCALATE

        # --- route verdict ---
        if verdict is not None and verdict.action == "EXPAND":
            new_files = [f for f in verdict.expand_files if f not in file_map]
            if not new_files:
                log.info(
                    "%s: scope-triage EXPAND — all %d file(s) already in file_map; skipping",
                    ticket.id,
                    len(verdict.expand_files),
                )
                return _ScopeGuardrailResult(
                    action="skip_iteration",
                    file_map=file_map,
                    feedback=None,
                )

            # --- EXPAND cap: split the overflow and let the parent proceed ---
            # Repeated EXPAND verdicts widen the scope and trigger another
            # implement pass, which is the costliest churn pattern.  Cap the
            # number of EXPAND events per ticket; on hitting the cap, hive the
            # would-be-expanded files off into a child ticket, REVERT them from
            # the working tree, and let the parent's in-scope work fall through
            # to the test gate (mirroring the REJECT path) instead of leaving
            # it permanently BLOCKED with its finished work undelivered.
            _MAX_SCOPE_TRIAGE_EXPANDS = 2
            prior_expands: list[TicketEvent] = [
                ev
                for ev in ctx.service.history(ticket.id)  # type: ignore[attr-defined]
                if ev.note and ev.note.startswith("scope-triage EXPAND")
            ]
            if len(prior_expands) >= _MAX_SCOPE_TRIAGE_EXPANDS:
                # --- duplicate-split dedup guard ---
                # Mirror the REJECT dedup: scan prior SPLIT events and collect
                # the files they already carved off (backticked). If every
                # overflow file was already split to a child, do NOT spawn
                # another — restore the tree and proceed.  This makes
                # resume-blocked productive: a resume that re-creates the same
                # overflow files restores and proceeds instead of re-blocking
                # and spawning a duplicate child.
                prior_splits = [
                    ev
                    for ev in ctx.service.history(ticket.id)  # type: ignore[attr-defined]
                    if ev.note and ev.note.startswith("scope-triage SPLIT")
                ]
                already_split: set[str] = set()
                for ev in prior_splits:
                    for m in _BACKTICK_RE.findall(ev.note or ""):
                        already_split.add(m)
                if already_split and all(f in already_split for f in new_files):
                    log.info(
                        "%s: scope-triage SPLIT dedup — all %d overflow file(s) "
                        "already split to a prior child; restoring and proceeding",
                        ticket.id,
                        len(new_files),
                    )
                    git_ops.restore_paths(repo_dir, target, out_of_scope)
                    return _ScopeGuardrailResult(
                        action="skip_iteration",
                        file_map=file_map,
                        feedback=None,
                    )

                child_ids = _spawn_scope_split_tickets(
                    ctx, ticket, new_files, verdict.justification
                )
                if not child_ids:
                    # Rare infra failure (child creation failed): keep the
                    # graceful-BLOCKED behavior with a clear note.
                    reason = (
                        f"scope-triage EXPAND cap reached "
                        f"({len(prior_expands)} prior EXPAND events) — no "
                        "scope-split child was spawned (create failed; see logs)"
                    )
                    log.warning("%s: %s", ticket.id, reason)
                    cls._finalize(
                        ctx,
                        ticket,
                        repo_dir,
                        branch,
                        reason,
                        ok=False,
                        reference_files=ref_files,
                        extra_roots=None,
                    )
                    return _ScopeGuardrailResult(
                        action="return",
                        outcome=Outcome(State.BLOCKED, reason),
                    )

                # Success: record a machine-parsable SPLIT event (files and
                # child id backticked so _BACKTICK_RE can recover them on a
                # later resume), restore the FULL out-of-scope set so only
                # in-scope changes remain, and fall through to the test gate.
                child_list = ", ".join(f"`{c}`" for c in child_ids)
                file_list = ", ".join(f"`{f}`" for f in new_files)
                ctx.service.add_step_event(
                    ticket.id,
                    f"scope-triage SPLIT: {file_list} → child {child_list} — "
                    "overflow removed from tree; parent proceeds with "
                    "in-scope work",
                )
                log.warning(
                    "%s: scope-triage EXPAND cap reached (%d prior EXPAND "
                    "events) — split %s into child %s; restoring overflow "
                    "and proceeding with in-scope work",
                    ticket.id,
                    len(prior_expands),
                    file_list,
                    child_list,
                )
                git_ops.restore_paths(repo_dir, target, out_of_scope)
                return _ScopeGuardrailResult(
                    action="skip_iteration",
                    file_map=file_map,
                    feedback=None,
                )

            for f in new_files:
                file_map.add(f)
            log.info(
                "%s: scope-triage EXPAND — %s",
                ticket.id,
                verdict.justification,
            )
            ctx.service.add_step_event(
                ticket.id,
                f"scope-triage EXPAND: {verdict.justification} "
                f"(added: {', '.join(new_files)})",
            )
            # Retroactive short-circuit: when every expand-file was
            # already modified in this pass, fall through to the test
            # gate instead of re-running the agent.
            if set(new_files).issubset(set(changed)):
                log.info(
                    "%s: scope-triage EXPAND retroactive — "
                    "all expanded files already modified; "
                    "skipping agent re-run",
                    ticket.id,
                )
                return _ScopeGuardrailResult(
                    action="skip_iteration",
                    file_map=file_map,
                    feedback=None,
                )
            else:
                return _ScopeGuardrailResult(
                    action="continue",
                    file_map=file_map,
                    feedback=None,
                )

        if verdict is not None and verdict.action == "REJECT":
            # Dedup guard: if ALL current out-of-scope files were
            # already REJECTed by a prior scope-triage step on this
            # ticket, the agent has seen this diff before and the
            # operator already has the signal. Don't emit another
            # event / bounce back to READY — treat as implicit
            # EXPAND so the implement loop can make actual progress.
            prior_rejects = [
                ev
                for ev in ctx.service.history(ticket.id)
                if ev.note and ev.note.startswith("scope-triage REJECT")
            ]
            already_rejected: set[str] = set()
            for ev in prior_rejects:
                for m in _BACKTICK_RE.findall(ev.note or ""):
                    already_rejected.add(m)
            new_oos = [f for f in out_of_scope if f not in already_rejected]
            if not new_oos:
                # The agent re-created files a prior REJECT already
                # cleaned. Don't bounce to READY again (that ping-pongs
                # forever) — but DON'T add them to file_map either, which
                # used to silently ship previously-REJECTed scope creep.
                # Clean them out of the tree again and fall through to the
                # test gate so the in-scope work can still make progress.
                log.warning(
                    "%s: duplicate scope-triage REJECT — all %d out-of-scope "
                    "file(s) re-created after a prior REJECT cleanup: %s. "
                    "Removing them again; not shipping without an explicit "
                    "EXPAND verdict.",
                    ticket.id,
                    len(out_of_scope),
                    ", ".join(out_of_scope),
                )
                git_ops.restore_paths(repo_dir, target, out_of_scope)
                return _ScopeGuardrailResult(
                    action="skip_iteration",
                    file_map=file_map,
                    feedback=None,
                )

            log.info(
                "%s: scope-triage REJECT — %s",
                ticket.id,
                verdict.justification,
            )
            git_ops.restore_paths(repo_dir, target, out_of_scope)
            # A REJECT is a send-back, not a spec-determined dead end: the
            # next pass gets the rejection as new feedback, so it is NOT
            # "the same attempt again". Persisting a spec fingerprint here
            # made preflight block the very re-run this send-back asks
            # for ("spec unchanged since last spec-determined implement
            # attempt", b346 2026-08-29). The ping-pong risk is already
            # bounded by the duplicate-REJECT guard above.
            cls._finalize(
                ctx,
                ticket,
                repo_dir,
                branch,
                summary,
                ok=False,
                reference_files=ref_files,
                extra_roots=None,
                write_spec_fingerprint=False,
            )
            file_list = ", ".join(f"`{f}`" for f in out_of_scope)
            return _ScopeGuardrailResult(
                action="return",
                outcome=Outcome(
                    State.READY,
                    f"scope-triage REJECT: {verdict.justification[:200]} "
                    f"— out-of-scope: {file_list}",
                ),
            )

        # ESCALATE (or agent error fall-through).
        justification = verdict.justification if verdict is not None else ""
        if _is_missing_context_reason(justification):
            # The classifier already saw the full diff on the re-ask; a
            # "truncated summary" reason would mislead the operator.
            justification = (
                "scope still ambiguous after reviewing the full per-file diff "
                "— the classifier could not decide EXPAND vs REJECT"
            )
        reason = (
            f"scope-triage ESCALATE: {justification}"
            if verdict is not None
            else (
                f"scope-triage agent error ({(triage_error or 'unknown')[:160]}) "
                "— escalated for human review; resume-blocked re-runs the triage"
            )
        )
        if resolution is not None:
            # Never re-escalate silently after a resume: surface the
            # operator's note so the loop is visible in the block note.
            ts, text = resolution.notes[-1]
            reason += (
                f" — re-escalated despite operator resume note ({ts}): "
                f"{text[:300]!r}; put the decision in the spec to proceed"
            )
        log.warning("%s: %s", ticket.id, reason)
        cls._finalize(
            ctx,
            ticket,
            repo_dir,
            branch,
            summary,
            ok=False,
            reference_files=ref_files,
            extra_roots=None,
        )
        file_list = ", ".join(f"`{f}`" for f in out_of_scope)
        return _ScopeGuardrailResult(
            action="return",
            outcome=Outcome(
                State.BLOCKED,
                f"{reason} — out-of-scope: {file_list}",
            ),
        )

    @classmethod
    def _resolve_language_instructions(
        cls, ctx: StageContext, ticket: Ticket, settings
    ) -> str:
        """Resolve the concatenated per-language instruction block, or
        ``""``. The repo's own ``.robotsix-mill/config.yaml`` ``languages``
        declaration (+ optional ``.robotsix-mill/language_instructions/``
        overrides) win over the central ``repos.yaml`` ``language``.
        """
        from ...config.repo_settings import resolve_language_instructions

        repo_dir = ctx.service.workspace(ticket).dir / "repo"
        return resolve_language_instructions(
            settings, repo_dir if repo_dir.exists() else None
        )
