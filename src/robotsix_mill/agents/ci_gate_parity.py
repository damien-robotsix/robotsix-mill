"""``audit_ci_gate_parity`` — deterministic detection of CI↔local gate-parity
drift in a member repo's ``scripts/check`` manifest vs its
``.github/workflows/`` CI jobs.

Managed repos document a CI↔local gate-parity invariant: ``scripts/check``
carries a ``GATES=`` array that must mirror the checks run by
``.github/workflows/ci.yml``.  That invariant keeps being violated, and
each recurrence costs a bespoke survey/audit finding:

- 2026-10-30/31 (86aa/13fd): CI gates had no local runner at all.
- 2026-11-27 (5443): the ``version-check`` CI job ran an inline
  ``grep -oP … | head -N | sort -u`` pipeline absent from local ``GATES``,
  so local runs passed and the failure only surfaced after push to main.

The shared-script remedy already exists in-tree (``scripts/check_*.py``
wired into both a ``GATES`` entry AND a dedicated CI job).  This module
provides a pure, unit-testable, no-LLM, no-network detector that
deterministically surfaces **candidates** for that drift family; the audit
agent does final triage and draft phrasing.
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from ..runtime.tracing import trace_stage

# Offense kinds.
UNWIRED_SHARED_SCRIPT = "UNWIRED_SHARED_SCRIPT"
INLINE_CONSISTENCY_CHECK = "INLINE_CONSISTENCY_CHECK"

# A ``run:`` step that invokes a shared check script.  The basename (or the
# exact script path) is what must appear in the GATES set.
_SHARED_SCRIPT_RE = re.compile(r"scripts/check_[\w-]+\.py")

# Conservative inline version/cross-file consistency one-liner signals
# (the 5443 offender was ``grep -oP … | head -N | sort -u``).
_INLINE_CONSISTENCY_RE = re.compile(
    r"\b(?:grep\b|sort\s+-u\b|uniq\b|head\s+-?n?\s*\d+|diff\b)",
    re.IGNORECASE,
)

# Targets an inline consistency one-liner plausibly grinds over.
_CONSISTENCY_TARGET_RE = re.compile(
    r"(?:version|pyproject(?:\.toml)?|uv\.lock|schema|example|CHANGELOG|docs/)",
    re.IGNORECASE,
)

# The ``GATES=( … )`` bash array declaration in ``scripts/check``.
_GATES_ARRAY_RE = re.compile(r"GATES\s*=\s*\((.*?)\)", re.DOTALL)

# A ``run:`` key line (inline value or block ``|``/``>`` introducer).
_RUN_KEY_RE = re.compile(r"^\s*run:\s*")


@dataclass(frozen=True)
class CIGateParityFinding:
    """A single CI↔local gate-parity finding.

    Attributes:
    ----------
    file:
        Repo-relative POSIX path of the offending workflow file.
    line:
        1-based line number of the offending ``run:`` step within the
        workflow file.
    kind:
        ``UNWIRED_SHARED_SCRIPT`` or ``INLINE_CONSISTENCY_CHECK``.
    inline_check:
        For ``UNWIRED_SHARED_SCRIPT``: the ``scripts/check_*.py`` path the CI
        step references.  For ``INLINE_CONSISTENCY_CHECK``: the inline
        one-liner text.
    suggested_script:
        The ``scripts/check_*.py`` path to wire in — the already-referenced
        script (unwired) or a stdlib-only name derived from the job id
        (inline).
    message:
        A precise, actionable one-paragraph description naming the file,
        line, and remedy.
    """

    file: str
    line: int
    kind: str
    inline_check: str
    suggested_script: str
    message: str


def _parse_gates(script_text: str) -> set[str]:
    """Parse the ``GATES=( … )`` bash array from a ``scripts/check`` manifest
    into a set of gate identifiers.

    Each entry is a ``"name|command"`` pair (bash word-splitting keeps the
    whole quoted entry as one token).  The returned set contains every gate
    name AND every ``scripts/check_*.py`` reference (full path + basename)
    found inside the entries, so a CI step is "wired" when either form is
    present.  A parse failure (or no ``GATES=`` declaration) returns an empty
    set — treated by the caller as "no gates", never a finding.
    """
    match = _GATES_ARRAY_RE.search(script_text)
    if not match:
        return set()
    try:
        tokens = shlex.split(match.group(1), comments=True)
    except ValueError:
        return set()

    gate_ids: set[str] = set()
    for token in tokens:
        name, sep, _cmd = token.partition("|")
        gate_ids.add(name.strip() if sep else token.strip())
        for shared in _SHARED_SCRIPT_RE.findall(token):
            gate_ids.add(shared)
            gate_ids.add(shared.rsplit("/", 1)[-1])
    return gate_ids


def _collect_run_lines(text: str) -> list[int]:
    """Regex pass: return the 1-based line number of every ``run:`` key."""
    return [
        i
        for i, line in enumerate(text.splitlines(), start=1)
        if _RUN_KEY_RE.match(line)
    ]


def _load_jobs(text: str) -> object:
    """Structurally load the ``jobs:`` mapping (or ``None`` on failure)."""
    import yaml

    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError:
        return None
    if not isinstance(doc, dict):
        return None
    return doc.get("jobs")


def _suggested_script_basename(job_id: str) -> str:
    """Derive a ``check_<topic>.py`` basename stem from a CI job id.

    Strips non-alphanumerics, drops a trailing ``_check`` suffix, and
    prefixes ``check_`` so e.g. ``version-check`` → ``check_version.py``.
    """
    topic = re.sub(r"[^A-Za-z0-9]+", "_", job_id or "").strip("_")
    topic = topic.removesuffix("_check")
    return f"check_{topic or 'consistency'}"


def _classify_run_step(
    rel: str,
    line: int,
    job_id: str,
    run: str,
    gates: set[str],
) -> CIGateParityFinding | None:
    """Classify one ``run:`` step against the parsed GATES set.

    Order matters: a referenced shared script is decided first (wired →
    nothing; unwired → ``UNWIRED_SHARED_SCRIPT``); only steps that do not
    reference any shared script fall through to the inline-consistency
    heuristic.
    """
    for shared in _SHARED_SCRIPT_RE.findall(run):
        if shared in gates or shared.rsplit("/", 1)[-1] in gates:
            continue
        return CIGateParityFinding(
            file=rel,
            line=line,
            kind=UNWIRED_SHARED_SCRIPT,
            inline_check=shared,
            suggested_script=shared,
            message=(
                f"{rel}:{line}: CI runs `{shared}` but `scripts/check` does not "
                "list it — wire it into the `GATES` array (mirror "
                "`scripts/check_version_consistency.py`)."
            ),
        )

    if _INLINE_CONSISTENCY_RE.search(run) and _CONSISTENCY_TARGET_RE.search(run):
        suggested = f"scripts/{_suggested_script_basename(job_id)}.py"
        return CIGateParityFinding(
            file=rel,
            line=line,
            kind=INLINE_CONSISTENCY_CHECK,
            inline_check=run.strip(),
            suggested_script=suggested,
            message=(
                f"{rel}:{line}: CI job '{job_id}' runs an inline "
                "version/cross-file consistency check with no counterpart in "
                f"the local `GATES` array (manifest `scripts/check` exists, "
                "but no gate matches this job's logic), so local runs pass "
                "while CI fails after push. Extract the inline check into a "
                f"stdlib-only `{suggested}` and wire it into both the CI job "
                "and the GATES array (mirror "
                "`scripts/check_schema_reference_sync.py` / "
                "`scripts/check_version_consistency.py`)."
            ),
        )

    return None


def _scan_run_steps(
    rel: str,
    text: str,
    jobs_root: object,
    gates: set[str],
    run_lines: list[int],
) -> list[CIGateParityFinding]:
    """YAML pass: inspect every job's ``steps[].run`` for gate-parity drift.

    ``run_lines`` (document-ordered, from the regex pass) provides the 1-based
    line number for each step's ``run:`` key.
    """
    findings: list[CIGateParityFinding] = []
    if not isinstance(jobs_root, dict):
        return findings

    line_iter = iter(run_lines)
    for job_id, job in jobs_root.items():
        if not isinstance(job, dict):
            continue
        steps = job.get("steps")
        if not isinstance(steps, list):
            continue
        for step in steps:
            if not isinstance(step, dict):
                continue
            if "run" not in step:
                # A ``uses:``/``name:``-only step has no ``run:`` key — it must
                # NOT consume a ``run_lines`` entry, or line attribution drifts.
                continue
            line = next(line_iter, 0)
            run = step.get("run")
            if not isinstance(run, str) or not run.strip():
                continue
            finding = _classify_run_step(rel, line, str(job_id), run, gates)
            if finding is not None:
                findings.append(finding)
    return findings


def audit_ci_gate_parity(repo_dir: Path) -> list[CIGateParityFinding]:
    """Scan *repo_dir*'s ``scripts/check`` manifest vs its
    ``.github/workflows/`` CI jobs and return gate-parity findings.

    Returns ``[]`` when ``scripts/check`` is absent (no local gate runner),
    when the ``GATES`` array cannot be parsed, or when there are no workflow
    files.  Flags two deterministic signals:

    - ``UNWIRED_SHARED_SCRIPT`` — a CI ``run:`` step references a
      ``scripts/check_*.py`` script that is not in the parsed GATES set.
    - ``INLINE_CONSISTENCY_CHECK`` — a CI ``run:`` step is a conservative
      version/cross-file consistency one-liner (grep / sort -u / uniq /
      head -N / diff over version/schema/docs/example targets) with no
      wired counterpart.
    """
    check_path = repo_dir / "scripts" / "check"
    if not check_path.is_file():
        return []
    try:
        check_text = check_path.read_text(encoding="utf-8")
    except OSError:
        return []

    gates = _parse_gates(check_text)
    if not gates:
        # No GATES declaration / parse failure / empty manifest — nothing to
        # match against; conservative no-finding.
        return []

    wf_dir = repo_dir / ".github" / "workflows"
    if not wf_dir.is_dir():
        return []

    paths = sorted(
        p for ext in ("*.yml", "*.yaml") for p in wf_dir.glob(ext) if p.is_file()
    )

    findings: list[CIGateParityFinding] = []
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        rel = path.relative_to(repo_dir).as_posix()
        run_lines = _collect_run_lines(text)
        findings.extend(_scan_run_steps(rel, text, _load_jobs(text), gates, run_lines))

    return findings


def _render_findings(findings: list[CIGateParityFinding]) -> str:
    """Render findings as precise, actionable text for the audit agent."""
    if not findings:
        return (
            "ci-gate-parity audit complete — **no CI↔local gate-parity drift "
            "detected**. Every `scripts/check_*.py` referenced from "
            "`.github/workflows/` is wired into the `GATES` array of "
            "`scripts/check`, and no unwired inline version/cross-file "
            "consistency one-liners were found."
        )
    out: list[str] = [
        f"ci-gate-parity audit complete — **{len(findings)} finding(s)**:",
        "",
    ]
    for f in findings:
        out.append(f"### {f.kind} — `{f.file}:{f.line}`")
        out.append(f"Suggested: `{f.suggested_script}`")
        out.append(f"```\n{f.inline_check}\n```")
        out.append(f.message)
        out.append("")
    return "\n".join(out)


def make_ci_gate_parity_tool(repo_dir: Path) -> Callable[[], str]:
    """Create the ``audit_ci_gate_parity`` agent tool closure.

    Follows the same factory pattern as ``make_workflow_caller_audit_tool``:
    wraps the deterministic detector in a closure scoped to *repo_dir* and
    self-registers into ``ToolRegistry``.
    """

    def audit_ci_gate_parity_tool() -> str:
        """Scan the repository's scripts/check GATES manifest against its
        .github/workflows/ CI jobs for CI↔local gate-parity drift: unwired
        scripts/check_*.py references and unwired inline version/cross-file
        consistency one-liners, returning each finding with file, line, and
        a suggested stdlib-only check script.
        """
        with trace_stage("audit_ci_gate_parity"):
            return _render_findings(audit_ci_gate_parity(repo_dir))

    from .tool_registry import ToolInfo, ToolRegistry

    if not any(t.name == "audit_ci_gate_parity" for t in ToolRegistry.list_tools()):
        ToolRegistry.register(
            ToolInfo(
                name="audit_ci_gate_parity",
                description=(
                    "Scan scripts/check (the GATES manifest) against "
                    ".github/workflows/ CI jobs for CI↔local gate-parity drift, "
                    "returning each finding with file, line, and a suggested "
                    "stdlib-only scripts/check_*.py check."
                ),
                category="exploration",
                parameters={},
            )
        )

    return audit_ci_gate_parity_tool
