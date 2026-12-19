"""CI log parsing / excerpt helpers for the worker's CI-monitor poll loop.

Extracted from ``poll_loops_ci``. This is the zero-coupled log
parsing/excerpt subsystem of the CI monitor: the functions take plain
parameters (no ``self``) and depend only on the module-level regex/const
constants defined here. ``poll_loops_ci.PollLoopsCiMixin`` and
``poll_loops`` re-import the helpers they call, keeping them importable
from their original ``poll_loops_ci`` path.
"""

from __future__ import annotations

import re
from typing import Any

from ...stages.ci_fix_audit import has_audit_signature, parse_audit_failure

# Agents read ticket descriptions through tool calls whose results are
# hard-capped well below 100K chars — an embedded log tail beyond that
# makes the whole description unreadable to them (the full logs stay one
# click away via the run link, and ci_fix re-fetches them itself).
_CI_LOG_EMBED_MAX_CHARS = 20_000


# Job-log section header emitted by ``GitHubForgeCIMixin._fetch_workflow_job_logs``
# (the ``— failing step:`` suffix is present only when the jobs API named one).
_JOB_SECTION_HEADER_RE = re.compile(
    r"^### Job: (.+?) \(id=[^)]*\)(?: — failing step: (.+))?$", re.MULTILINE
)
# GitHub Actions error annotation; a failing step's last line is
# ``##[error]Process completed with exit code N.`` — anything after the
# last marker is post-step / post-job cleanup noise.
_CI_ERROR_MARKER = "##[error]"
# Over-cap excerpt shape per failed job: this many lines around every
# ``##[error]`` marker, plus this many lines before the step exits.
_CI_ERROR_CONTEXT_LINES = 10
_CI_STEP_EXIT_TAIL_LINES = 60


def _drop_after_last_error(section: str) -> str:
    """Cut *section* after its last ``##[error]`` line (cleanup noise)."""
    lines = section.splitlines()
    errs = [i for i, line in enumerate(lines) if _CI_ERROR_MARKER in line]
    if not errs:
        return section.rstrip()
    return "\n".join(lines[: errs[-1] + 1])


def _error_excerpt(section: str) -> str:
    """Header, lines around each ``##[error]`` and the lines before the exit."""
    lines = section.splitlines()
    keep = {
        i
        for i in range(min(3, len(lines)))
        if i == 0 or lines[i].startswith("Job URL:")
    }
    errs = [i for i, line in enumerate(lines) if _CI_ERROR_MARKER in line]
    end = errs[-1] if errs else len(lines) - 1
    keep.update(range(max(0, end - _CI_STEP_EXIT_TAIL_LINES), end + 1))
    for i in errs:
        keep.update(
            range(
                max(0, i - _CI_ERROR_CONTEXT_LINES),
                min(end + 1, i + _CI_ERROR_CONTEXT_LINES + 1),
            )
        )
    out: list[str] = []
    prev = -1
    for i in sorted(keep):
        if i > prev + 1:
            out.append("[…]")
        out.append(lines[i])
        prev = i
    return "\n".join(out)


# First-error excerpt scan. Boilerplate carrying no diagnostic signal (job
# section headers, GitHub ``##[group]``/``##[command]`` framing) is skipped so
# the "first meaningful error" is a concrete cause — an audit advisory id, a
# compile/lint error, a ``##[error]`` marker — not a header line.
_FIRST_ERROR_NOISE_RE = re.compile(
    r"^(?:### Job:|##\[(?:group|section|command|endgroup)\])"
)
# The first-error signature: a CI ``##[error]`` marker, an OSV advisory id, or
# an error/failure keyword with a concrete subject.
_FIRST_ERROR_SIG_RE = re.compile(
    r"##\[error\]|\bCVE-\d{4}-\d+|\bGHSA-[\w-]+|"
    r"\b(?:error|fatal|failed|FAILED)\b|not found|No such file|undefined|Cannot find"
)


def _first_error_excerpt(logs: str) -> str | None:
    """Return the first meaningful error line in *logs*, or ``None``.

    The embedded log tail is truncated to the last ``_CI_LOG_EMBED_MAX_CHARS``
    chars, which can silently drop the first real cause (an audit advisory
    rows/diff, the first compile/lint error) when it sits far above the kept
    tail.  Prepend this excerpt so refine can always name a concrete change
    instead of short-circuiting (auto-approve gate 6) on an unactionable tail
    and leaving the branch red with the ticket parked in human approval.
    """
    for line in logs.splitlines():
        text = line.strip()
        if not text:
            continue
        if _FIRST_ERROR_NOISE_RE.match(text):
            continue
        if _FIRST_ERROR_SIG_RE.search(text):
            cleaned = re.sub(r"##\[error\]\s*", "", text).strip()
            # Drop the GitHub runner timestamp prefix (``2026-11-14T10:00:00Z ``).
            return re.sub(r"^\d{4}-\d{2}-\d{2}T[\d:.]+Z?\s*", "", cleaned)
    return None


def _failed_step_logs(log: str, headers: list[re.Match[str]]) -> tuple[str, bool]:
    """Narrow per-job sections to their failing-step output.

    Always drops what follows each job's last ``##[error]`` line; when the
    result still exceeds the embed cap, keeps only the error context and
    the lines before each step exits, splitting the budget across jobs so
    an early job's error is never cut off by a later job's output. Returns
    the text and whether it was excerpted.
    """
    bounds = [m.start() for m in headers] + [len(log)]
    sections = [log[bounds[i] : bounds[i + 1]] for i in range(len(headers))]
    preamble = log[: bounds[0]].strip()
    trimmed = "\n\n".join(_drop_after_last_error(s) for s in sections)
    if preamble:
        trimmed = preamble + "\n\n" + trimmed
    if len(trimmed) <= _CI_LOG_EMBED_MAX_CHARS:
        return trimmed, False
    share = _CI_LOG_EMBED_MAX_CHARS // len(sections) - 2
    excerpts = []
    for s in sections:
        ex = _error_excerpt(s)
        if len(ex) > share:
            # Keep the header line and the end (the exit / last error).
            head, _, rest = ex.partition("\n")
            keep = max(0, share - len(head) - 5)
            ex = head + "\n[…]\n" + rest[len(rest) - keep :]
        excerpts.append(ex)
    return "\n\n".join(excerpts), True


# Dependency-audit gate signature (the shared python-ci.yml ``Dependency
# audit (CVE scan)`` step plus the ``Dependency audit (SARIF)`` job, often
# alongside the caller's ``quality`` mirror job, or a standalone
# ``supply-chain`` uv-audit job). Its remediation is deterministic —
# ``uv lock --upgrade-package`` for the flagged package — so a raw
# truncated-log body would send the ticket to refine, which correctly parks
# an unnameable edit (auto-approve gate 6) and leaves the branch red. Emit a
# complete spec naming that concrete change instead, which trips the refine
# mechanical fast-path (``_draft_has_complete_spec``) and routes the failure
# straight to the deterministic ci-fix dependency path.
_AUDIT_GATE_NAME_RE = re.compile(
    r"dependency audit|cve scan|audit dependencies|\buv audit|pip-audit|supply-chain",
    re.IGNORECASE,
)


def _dependency_audit_scope_body(logs: str, run: dict[str, Any]) -> str | None:
    """Complete spec-scope body when run *run* failed on the audit gate.

    Returns ``None`` unless the fetched job logs show the audit gate as the
    ONLY failing class: every ``### Job:`` section must carry the audit
    signature — an advisory id or ``Found N known vulnerabilities`` line in
    the section text, or a failing step/job whose name IS the audit gate
    (``Dependency audit (CVE scan)``, ``Dependency audit (SARIF)``,
    ``Audit dependencies``, ``supply-chain``). This mirrors the shape the
    deterministic ci-fix audit pass relies on; when a non-audit step is also
    failing (tests, lint), the generic raw-log body stays the right scope.
    """
    headers = list(_JOB_SECTION_HEADER_RE.finditer(logs))
    if not headers:
        return None
    for i, h in enumerate(headers):
        end = headers[i + 1].start() if i + 1 < len(headers) else len(logs)
        section = logs[h.start() : end]
        if not (has_audit_signature(section) or _AUDIT_GATE_NAME_RE.search(h.group(0))):
            return None

    flagged = ""
    plan = parse_audit_failure(logs)
    if plan is not None:
        advs = ", ".join(f"`{a}`" for a in plan.advisories) or "unknown"
        pkgs = "`, `".join(plan.packages)
        flagged = (
            f"\n\nAdvisories flagged in this run's log: {advs}; upgrade: `{pkgs}`."
        )

    run_id = run.get("id")
    run_url = run.get("html_url", "")
    return (
        "> **Dependency-audit gate.** Every failing step of this run carries "
        "the dependency-audit signature (a `uv audit` / `pip-audit` CVE scan "
        "flagging a vulnerable package), so the remediation is deterministic "
        "— no design decision is needed.\n"
        "\n"
        "## Problem\n"
        "\n"
        "The dependency-audit gate fails: a (usually transitive) package in "
        "`uv.lock` is flagged by a still-open advisory, and the audit "
        "artifact jobs fail together (`quality`, `<workflow> / Tests` with "
        "failing step `Dependency audit (CVE scan)`, `<workflow> / "
        "Dependency audit (SARIF)`, or the `supply-chain` uv-audit job).\n"
        "\n"
        "## Scope\n"
        "\n"
        "- `uv.lock`: bump the flagged package(s) with "
        "`uv lock --upgrade-package <pkg>` (one per still-open advisory).\n"
        "- Get each advisory id and package from the `Dependency audit "
        "(CVE scan)` / `Dependency audit (SARIF)` step log of run "
        f"[{run_id}]({run_url}) above — `api.osv.dev` is unreachable from "
        "the sandbox, so `uv audit` runs only in CI."
        f"{flagged}\n"
        "\n"
        "## Acceptance criteria\n"
        "\n"
        "- `uv.lock` is updated so the flagged advisory no longer fails the "
        "dependency-audit step (`uv lock --check` passes).\n"
        "- No source changes beyond the lockfile bump."
    )


def _ci_log_body_parts(
    logs: str, ansi_re: re.Pattern[str], workflow: str = ""
) -> list[str]:
    """Markdown body parts embedding the failed job/step log output.

    With ``### Job:`` sections (GitHub job logs), name every failed
    job/step up front and embed only their failing-step output, excerpted
    around ``##[error]`` markers when over the cap. Without sections, fall
    back to a bounded tail of the whole log.
    """
    stripped = ansi_re.sub("", logs)
    parts: list[str] = []
    headers = list(_JOB_SECTION_HEADER_RE.finditer(stripped))
    if headers:
        prefix = f"{workflow} / " if workflow else ""
        parts.append(
            "**Failed:** "
            + "; ".join(
                f"`{prefix}{m.group(1).strip()}"
                + (f" › {m.group(2).strip()}" if m.group(2) else "")
                + "`"
                for m in headers
            )
        )
        parts.append("")
        stripped, excerpted = _failed_step_logs(stripped, headers)
        if excerpted:
            parts.append(
                "_Failing-step excerpt below (lines around `##[error]` "
                "markers and before each step exits — full logs at the run "
                "link above)._"
            )
    if len(stripped) > _CI_LOG_EMBED_MAX_CHARS:
        first_error = _first_error_excerpt(stripped)
        stripped = stripped[-_CI_LOG_EMBED_MAX_CHARS:]
        parts.append(
            "_Log tail below (truncated to the last "
            f"{_CI_LOG_EMBED_MAX_CHARS:,} chars — full logs at the run "
            "link above)._"
        )
        if first_error:
            parts.append(f"\n**First error:** `{first_error}`\n")
    parts.extend(["```", stripped, "```"])
    return parts


# Upstream Dependabot-internal failure signature. A scheduled Dependabot
# update run (``dynamic/dependabot/*`` workflow, e.g. ``docker in /. -
# Update #…``) can crash inside Dependabot's own Ruby code: the
# ``dependabot-updater`` operation frames plus ``sorbet-runtime``
# type-validation frames (robotsix-auto-mail 2026-09-29, 2026-11-17 — stack
# entirely in ``dependabot-updater/lib/dependabot/updater/operations/
# update_all_versions.rb`` + ``sorbet-runtime/…/call_validation_2_7.rb``).
# That is upstream Dependabot infrastructure, not a defect in this repo's
# code or CI: no repo change can fix it, and refine short-circuits the
# resulting ticket to ``human_issue_approval``. The monitor classifies such
# runs as non-actionable and does NOT file a ticket.
_DEPENDABOT_WF_PATH_RE = re.compile(r"^dynamic/dependabot/")
_DEPENDABOT_STEP_NAME = "Run Dependabot"
# Upstream gem directory markers. The ``sorbet-runtime`` frames resolve into a
# versioned gem path (``.../sorbet-runtime-0.5.11903/lib/types/...``), so the
# marker tolerates an optional ``-<version>/`` segment before the slash.
_DEPENDABOT_UPDATER_RE = re.compile(r"dependabot-updater(?:-[0-9][^/]*)?/")
_SORBET_RUNTIME_RE = re.compile(r"sorbet-runtime(?:-[0-9][^/]*)?/")
# Ruby backtrace frames: ``/abs/path/to/file.rb:123:in `method'`` (a
# ``from `` / ``N: `` prefix is tolerated for sorbet's ``bind_call`` trampolines).
_RUBY_FRAME_RE = re.compile(
    r"^\s*(?:from\s+)?(?:[0-9]+:\s*)?(/\S+\.rb):\d+(?::in\s+`[^']+')?",
    re.MULTILINE,
)


def _is_dependabot_internal_failure(wf_path: str, logs: str) -> bool:
    """True when run *logs* match the upstream-Dependabot crash signature.

    Classified non-actionable only when ALL of:
      * the workflow path is ``dynamic/dependabot/*`` (Dependabot's own
        scheduled update workflow, not a PR-gate workflow);
      * every failed job's failing step is ``Run Dependabot``;
      * every Ruby backtrace frame in the log resolves to an upstream path
        (``dependabot-updater/…`` or ``sorbet-runtime/…``), with at least
        one frame inside ``dependabot-updater`` code.

    Any deviation (a different workflow path, a different failing step, a
    frame outside the upstream path families, or no recognizable backtrace)
    keeps the run actionable — a repo defect surfacing through the
    Dependabot step must still file a ticket.
    """
    if not _DEPENDABOT_WF_PATH_RE.match(wf_path):
        return False
    headers = list(_JOB_SECTION_HEADER_RE.finditer(logs))
    if not headers:
        return False
    if any((h.group(2) or "").strip() != _DEPENDABOT_STEP_NAME for h in headers):
        return False
    frames = [m.group(1) for m in _RUBY_FRAME_RE.finditer(logs)]
    if not any(_DEPENDABOT_UPDATER_RE.search(f) for f in frames):
        return False
    return all(
        _DEPENDABOT_UPDATER_RE.search(f) or _SORBET_RUNTIME_RE.search(f) for f in frames
    )
