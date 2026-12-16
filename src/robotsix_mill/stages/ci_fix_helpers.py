"""Stateless helpers extracted from ci_fix.py — formatters, hashing, and _FailingContext."""

from __future__ import annotations

import contextlib
import hashlib
import logging
import re
import subprocess
from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

if TYPE_CHECKING:
    from ..core.models import Ticket
    from .base import StageContext

from ..core.text_utils import head_tail_keep
from ..core.workspace import (
    read_counter as _read_counter,
)
from ..core.workspace import (
    write_counter as _write_counter,
)
from ..scm.forge.base import Forge
from ..scm.vcs import git_ops

__all__ = ["_read_counter", "_write_counter"]

_log = logging.getLogger("robotsix_mill.stages.ci_fix_helpers")

_CI_REFRESH_COUNTER = "ci_fix_refresh_attempts.txt"
_CI_FAILURE_FINGERPRINT = "ci_failure_fingerprint.txt"
_CI_IDENTICAL_FAILURE_COUNT = "ci_identical_failure_count.txt"
# Hard per-ticket cap counter (total agent invocations for the same failing
# check-set) and the check-set snapshot it resets against. Unlike
# _CI_FAILURE_FINGERPRINT this key does NOT include the branch HEAD sha, so a
# runaway loop that keeps pushing fresh-but-still-failing commits cannot reset
# it every cycle.
_CI_TOTAL_ATTEMPT_COUNT = "ci_fix_total_attempts.txt"
_CI_ATTEMPT_CHECKSET = "ci_fix_attempt_checkset.txt"

# Check-run names that are CodeQL-related (case-insensitive contains).
_CODQL_CHECK_NAMES = frozenset({"codeql", "code-scanning", "code scanning"})


def _write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _workspace_repo_dir(ctx: StageContext, ticket: Ticket) -> str | None:
    """Return the ticket's workspace clone dir, or None if missing."""
    ws = ctx.service.workspace(ticket)
    repo = ws.dir / "repo"
    if not (repo / ".git").exists():
        return None
    return str(repo)


def _clip_text(text: str, max_chars: int) -> str:
    """Clip *text* to *max_chars* characters, preferring a line boundary."""
    if max_chars <= 0 or len(text) <= max_chars:
        return text
    cut = text.rfind("\n", 0, max_chars)
    clipped = text[:cut] if cut != -1 else text[:max_chars]
    omitted = len(text) - len(clipped)
    return f"{clipped}\n[... {omitted} chars omitted]"


def _bounded_multi_run_log_text(
    run_blocks: list[tuple[str, str]],
    max_chars: int,
) -> str:
    """Concatenate per-run ``(header, log_body)`` blocks under *max_chars*.

    The forge already windows each job log on the FIRST failure marker, so
    each run's body leads with its first-error window.  When the combined
    text exceeds *max_chars* we give every run an equal budget and keep a
    head+tail window of that run's body — preserving the first-error signal
    of earlier runs instead of blind tail-keeping the whole concatenation
    (which drops earlier runs entirely).  *max_chars* <= 0 returns the
    concatenation uncapped.
    """
    if not run_blocks:
        return ""
    if max_chars <= 0:
        return "\n".join(header + body for header, body in run_blocks)
    total = sum(len(header) + len(body) for header, body in run_blocks)
    if total <= max_chars:
        return "\n".join(header + body for header, body in run_blocks)

    per_run = max(500, max_chars // max(1, len(run_blocks)))
    parts: list[str] = []
    for header, body in run_blocks:
        if len(body) > per_run:
            body = head_tail_keep(body, per_run, label="job logs")
        parts.append(header + body)
    joined = "\n".join(parts)
    if len(joined) > max_chars:
        joined = head_tail_keep(joined, max_chars, label="job logs")
    return joined


def _format_code_scanning_alerts(
    alerts: list[dict[str, Any]],
    max_alerts: int = 40,
) -> str:
    """Render open code-scanning (CodeQL) alerts as a markdown block. These
    come from the security/code-scanning API, NOT the workflow job logs, so
    without them the agent can't see what a CodeQL check actually flagged.

    *max_alerts* caps the rendered lines; ``0`` disables the cap.
    """
    if not alerts:
        return ""
    lines = ["**Code-scanning alerts (CodeQL — these are NOT in the job logs):**"]
    shown = alerts if max_alerts <= 0 else alerts[:max_alerts]
    for a in shown:
        loc = a.get("path", "")
        if a.get("line"):
            loc += f":{a['line']}"
        sev = a.get("severity") or "?"
        lines.append(f"- [{sev}] `{a.get('rule', '')}` {loc}: {a.get('message', '')}")
    if max_alerts > 0 and len(alerts) > max_alerts:
        lines.append(f"- ... {len(alerts) - max_alerts} more alert(s) omitted")
    return "\n".join(lines)


def _partition_alerts_by_diff(
    alerts: list[dict[str, Any]], changed_paths: set[str]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Split open code-scanning alerts into (in_scope, out_of_scope).

    An alert is IN SCOPE when its repo-relative ``path`` is among the PR's
    changed files; otherwise it is an out-of-scope candidate. Alerts with an
    empty/missing ``path`` are treated as out-of-scope (cannot prove they are
    in the diff).
    """
    in_scope: list[dict[str, Any]] = []
    out_of_scope: list[dict[str, Any]] = []
    for a in alerts:
        path = a.get("path", "")
        if path and path in changed_paths:
            in_scope.append(a)
        else:
            out_of_scope.append(a)
    return in_scope, out_of_scope


def _pr_changed_paths(forge: Forge, branch: str) -> set[str]:
    # Best-effort: if pr_files cannot be fetched, the set is empty → no alert
    # is provably in-diff → the stage falls back to today's behaviour (may
    # spawn). This is the conservative direction and is intentional.
    try:
        return {f.get("path", "") for f in forge.pr_files(source_branch=branch)} - {""}
    except Exception:
        return set()


def _alert_loc(a: dict[str, Any]) -> str:
    """Return the ``path`` or ``path:line`` location string for an alert."""
    loc: str = a.get("path", "")
    if a.get("line"):
        loc += f":{a['line']}"
    return loc


def _format_alert_refs(alerts: list[dict[str, Any]]) -> str:
    """Render alerts as a compact ``rule @ path:line`` semicolon list."""
    return "; ".join(f"{a.get('rule', '')} @ {_alert_loc(a)}" for a in alerts)


def _format_labelled_alerts(
    in_scope: list[dict[str, Any]],
    out_of_scope: list[dict[str, Any]],
    max_alerts: int = 40,
) -> str:
    """Render code-scanning alerts split into in-diff / untouched sections.

    Each alert is explicitly marked so the agent (and any downstream fixer)
    sees which alerts it MUST fix in-scope versus which may be out of scope.
    *max_alerts* caps each section independently; ``0`` disables the cap.
    """
    if not in_scope and not out_of_scope:
        return ""
    lines = ["**Code-scanning alerts (CodeQL — these are NOT in the job logs):**"]
    if in_scope:
        lines.append(
            "The following CodeQL alert(s) are located in THIS PR's own changed "
            "files and MUST be fixed in-scope — do NOT report OUT_OF_SCOPE for "
            "them:"
        )
        shown_in = in_scope if max_alerts <= 0 else in_scope[:max_alerts]
        for a in shown_in:
            sev = a.get("severity") or "?"
            lines.append(
                f"- [{sev}] `{a.get('rule', '')}` {_alert_loc(a)}: "
                f"{a.get('message', '')} — IN THIS PR'S DIFF — must fix"
            )
        if max_alerts > 0 and len(in_scope) > max_alerts:
            lines.append(
                f"- ... {len(in_scope) - max_alerts} more in-scope alert(s) omitted"
            )
    if out_of_scope:
        lines.append("Alert(s) in untouched files (may be out of scope):")
        shown_out = out_of_scope if max_alerts <= 0 else out_of_scope[:max_alerts]
        for a in shown_out:
            sev = a.get("severity") or "?"
            lines.append(
                f"- [{sev}] `{a.get('rule', '')}` {_alert_loc(a)}: "
                f"{a.get('message', '')} — untouched file (out-of-scope candidate)"
            )
        if max_alerts > 0 and len(out_of_scope) > max_alerts:
            lines.append(
                f"- ... {len(out_of_scope) - max_alerts} more out-of-scope alert(s) omitted"
            )
    return "\n".join(lines)


def _format_alert_summary_block(
    alerts: list[dict[str, Any]] | None,
    *,
    codeql_failing: bool = False,
    max_alerts: int = 40,
) -> str:
    """Render a compact CodeQL alert summary for top-of-prompt injection.

    Returns a short bullet list of ``rule @ path:line`` entries so the
    agent sees exactly which alerts to fix without having to read through
    the full failing summary first.

    When *codeql_failing* is True and *alerts* is empty/None, emits an
    explicit could-not-retrieve notice so the ci_fix worker escalates
    rather than blocking on an un-actionable empty summary.

    *max_alerts* caps the rendered lines; ``0`` disables the cap.
    """
    if not alerts:
        if codeql_failing:
            return (
                "**CodeQL alerts could not be retrieved from the code-scanning API — "
                "the CodeQL check is failing but alert details are unavailable.**\n"
            )
        return ""
    lines = [
        "**CodeQL alerts to fix (extracted for fast reference — rule ID and location):**"
    ]
    shown = alerts if max_alerts <= 0 else alerts[:max_alerts]
    for a in shown:
        lines.append(f"- `{a.get('rule', '?')}` @ {_alert_loc(a)}")
    if max_alerts > 0 and len(alerts) > max_alerts:
        lines.append(f"- ... {len(alerts) - max_alerts} more alert(s) omitted")
    lines.append("")
    return "\n".join(lines)


# Check-run conclusions that are terminal failures (mirrors github_ci._FAILING_CONCLUSIONS).
_FAILING_CONCLUSIONS = frozenset(
    {"failure", "timed_out", "action_required", "startup_failure"}
)


def _check_indicator(conclusion: str | None) -> str:
    """Return a visual pass/fail indicator for a check run's conclusion.

    Trace-review dc631bde5ede9e369156b954ab6e00cc identified that the
    old ``Failing check #N`` header was ambiguous — the agent couldn't
    tell which checks passed and which failed without fetching logs.
    """
    if conclusion in _FAILING_CONCLUSIONS:
        return "❌ FAILED:"
    return "✅ PASSED:"


def _format_annotations(
    anns: list[dict[str, Any]],
    max_annotations: int,
) -> list[str]:
    """Render ``**Annotations:**`` lines, capped to *max_annotations* (0 = uncapped)."""
    if not anns:
        return []
    shown = anns if max_annotations <= 0 else anns[:max_annotations]
    lines: list[str] = ["\n**Annotations:**"]
    for a in shown:
        loc = f"{a['path']}"
        if a.get("start_line"):
            loc += f":{a['start_line']}"
        lines.append(f"- [{a['level']}] {loc}: {a['message']}")
    if max_annotations > 0 and len(anns) > max_annotations:
        lines.append(f"- ... {len(anns) - max_annotations} more annotation(s) omitted")
    return lines


def _collect_annotation_lines(failing: list[dict[str, Any]]) -> list[str]:
    """Collect ``- [level] path:line: message`` lines for all failing checks."""
    lines: list[str] = []
    for chk in failing:
        for a in chk.get("annotations") or []:
            loc = f"{a['path']}"
            if a.get("start_line"):
                loc += f":{a['start_line']}"
            lines.append(f"- [{a.get('level', '?')}] {loc}: {a.get('message', '')}")
    return lines


def _collect_alert_lines(
    alerts: list[dict[str, Any]] | None,
    changed_paths: set[str] | None,
) -> list[str]:
    """Collect compact code-scanning alert lines for the compact summary."""
    if not alerts:
        return []
    in_scope, out_of_scope = (
        _partition_alerts_by_diff(alerts, changed_paths)
        if changed_paths is not None
        else (alerts, [])
    )
    lines: list[str] = []
    for a in in_scope:
        lines.append(
            f"- [{a.get('severity', '?')}] `{a.get('rule', '')}` "
            f"{_alert_loc(a)}: {a.get('message', '')}"
        )
    for a in out_of_scope:
        lines.append(
            f"- [{a.get('severity', '?')}] `{a.get('rule', '')}` "
            f"{_alert_loc(a)}: {a.get('message', '')} (out-of-scope candidate)"
        )
    return lines


def _render_bounded_signatures(
    title: str,
    lines: list[str],
    limit: int,
    noun: str,
) -> list[str]:
    """Render a bounded ``<title>`` + bullet-list section for the compact summary."""
    if not lines:
        return []
    out: list[str] = [title]
    out.extend(lines[:limit])
    if len(lines) > limit:
        out.append(f"- ... {len(lines) - limit} more {noun} omitted")
    out.append("")
    return out


def _build_failing_summary(
    failing: list[dict[str, Any]],
    log_text: str = "",
    alerts: list[dict[str, Any]] | None = None,
    changed_paths: set[str] | None = None,
    max_annotations: int = 40,
    max_alerts: int = 40,
) -> str:
    """Build a markdown summary from the failing check list.

    When *log_text* is provided (non-empty), it is included under a
    **Job logs:** heading. When *alerts* (open code-scanning/CodeQL alerts)
    are provided they are listed too — they don't appear in the job logs.
    When *changed_paths* is provided, the alerts are partitioned against the
    PR's own diff and rendered with explicit in-scope / out-of-scope labels.

    *max_annotations* / *max_alerts* bound the non-log portions (check
    annotations and code-scanning alert lists) so a CodeQL-heavy failure
    can't blow up the prompt; ``0`` disables the respective cap.

    A compact alert summary is injected at the **top** of the prompt so the
    agent can quickly identify what to fix without speculative reasoning.
    """
    parts = []
    # Inject compact alert summary at the very top for fast reference.
    codeql_failing = _only_codeql_failing(failing)
    parts.append(
        _format_alert_summary_block(
            alerts, codeql_failing=codeql_failing, max_alerts=max_alerts
        )
    )
    for chk in failing:
        parts.append(
            f"## {_check_indicator(chk.get('conclusion', 'failure'))} {chk['name']}"
        )
        if chk.get("summary"):
            parts.append(f"\n**Summary:**\n{chk['summary']}")
        if chk.get("text"):
            parts.append(f"\n**Details:**\n{chk['text']}")
        anns = chk.get("annotations") or []
        parts.extend(_format_annotations(anns, max_annotations))
        parts.append("")
    if changed_paths is None:
        alert_block = _format_code_scanning_alerts(alerts or [], max_alerts=max_alerts)
    else:
        in_scope, out_of_scope = _partition_alerts_by_diff(alerts or [], changed_paths)
        alert_block = _format_labelled_alerts(
            in_scope, out_of_scope, max_alerts=max_alerts
        )
    if alert_block:
        parts.append(alert_block)
        parts.append("")
    if log_text:
        parts.append("**Job logs:**")
        parts.append("```")
        parts.append(log_text)
        parts.append("```")
        parts.append("")
    return "\n".join(parts)


FAILING_RUN_EVIDENCE_HEADING = "## Failing run evidence"
_EVIDENCE_TAIL_LINES = 80
_EVIDENCE_MAX_PACKAGE_LINES = 200
_RUN_URL_RE = re.compile(r"https?://[^\s)\]>,]+/actions/runs/\d+[^\s)\]>,]*")
# GitHub Actions log lines carry an ISO-8601 timestamp prefix.
_LOG_TS_PREFIX_RE = re.compile(r"^\d{4}-\d\d-\d\dT[\d:.]+Z\s?")
_INSTALLED_PACKAGE_RES = (
    # uv: ` + pytest==9.1.1`
    re.compile(r"^\s*\+\s+[A-Za-z0-9][\w.\-]*(?:\[[^\]]*\])?==\S+\s*$"),
    # pip: `Successfully installed pytest-9.1.1 anyio-4.14.2`
    re.compile(r"^\s*Successfully installed\s+\S"),
    # pytest session header: `platform … -- Python 3.14.0, pytest-9.1.1, …`
    re.compile(r"^\s*platform \S+ -- Python \S+, pytest-\S+"),
    re.compile(r"^\s*plugins: \S"),
)


def _job_log_text(failing_summary: str) -> str:
    """Return the fenced ``**Job logs:**`` body of *failing_summary* ("" if none)."""
    marker = "**Job logs:**"
    idx = failing_summary.find(marker)
    if idx < 0:
        return ""
    rest = failing_summary[idx + len(marker) :].lstrip("\n")
    if rest.startswith("```"):
        rest = rest[3:].lstrip("\n")
    end = rest.rfind("```")
    if end >= 0:
        rest = rest[:end]
    return rest.rstrip()


def build_failing_run_evidence(failing_summary: str) -> str:
    """Build the ``## Failing run evidence`` block for a spawned ticket.

    The ci_fix-spawned dependency ticket is implemented and reviewed by
    stages that cannot read the CI log; without this block they guessed at
    the CI environment (which pytest CI installs, which warning fires) and
    parked at awaiting_user_reply for facts the log contained. Carries the
    failing run URL(s), the installed-package lines, and the last
    ``_EVIDENCE_TAIL_LINES`` lines of the (already failing-step-narrowed)
    job log. Returns "" when *failing_summary* carries none of these.
    """
    urls = list(dict.fromkeys(_RUN_URL_RE.findall(failing_summary)))
    log_text = _job_log_text(failing_summary)
    lines = [_LOG_TS_PREFIX_RE.sub("", ln) for ln in log_text.splitlines()]
    packages = [
        ln.strip() for ln in lines if any(p.search(ln) for p in _INSTALLED_PACKAGE_RES)
    ]
    packages = list(dict.fromkeys(packages))[:_EVIDENCE_MAX_PACKAGE_LINES]
    tail = [ln for ln in lines if ln.strip()][-_EVIDENCE_TAIL_LINES:]
    if not (urls or packages or tail):
        return ""
    parts = [
        FAILING_RUN_EVIDENCE_HEADING,
        "",
        (
            "_Copied from the failing CI run's log — authoritative over any "
            "guess about the CI environment. Use `fetch_ci_logs(run_id=…)` for "
            "more._"
        ),
        "",
    ]
    if urls:
        parts.append("**Run:** " + ", ".join(urls))
        parts.append("")
    if packages:
        parts.append("**Installed packages:**")
        parts.append("```")
        parts.extend(packages)
        parts.append("```")
        parts.append("")
    if tail:
        parts.append(f"**Failing step log (last {len(tail)} lines):**")
        parts.append("```")
        # Neutralise inner fences so the excerpt cannot close the block.
        parts.extend(ln.replace("```", "'''") for ln in tail)
        parts.append("```")
        parts.append("")
    return "\n".join(parts)


def extract_failing_run_evidence(text: str) -> str:
    """Return the ``## Failing run evidence`` section of *text* ("" if absent).

    The section ends at the next ``## `` heading outside a code fence.
    """
    out: list[str] = []
    in_section = False
    in_fence = False
    for line in text.splitlines():
        if not in_section:
            if line.strip() == FAILING_RUN_EVIDENCE_HEADING:
                in_section = True
                out.append(line)
            continue
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        elif not in_fence and line.startswith("## "):
            break
        out.append(line)
    return "\n".join(out).strip()


# Advisory/CVE identifiers a security gate (Trivy container scan, uv audit,
# CodeQL, …) prints in the failing log. Canonical forms across scanners:
# CVE-YYYY-NNNN, GHSA-xxxx-xxxx-xxxx, PYSEC-YYYY-NNN, OSV-YYYY-NNN,
# RUSTSEC-YYYY-NNNN, USN-NNNN-N.
_ADVISORY_ID_RE = re.compile(
    r"\b(?:"
    r"CVE-\d{4}-\d{4,}"
    r"|GHSA(?:-[0-9a-z]{4}){3}"
    r"|PYSEC-\d{4}-\d+"
    r"|OSV-\d{4}-\d+"
    r"|RUSTSEC-\d{4}-\d+"
    r"|USN-\d+-\d+"
    r")\b",
    re.IGNORECASE,
)
# GitHub Actions run URLs end in /actions/runs/<id>; the id is what the
# fetch_ci_logs(run_id=…) tool accepts.
_RUN_ID_RE = re.compile(r"/actions/runs/(\d+)")


def extract_run_ids(failing_summary: str) -> list[str]:
    """Return the unique failing-run ids referenced in *failing_summary*.

    The id is the *failing_summary*'s run URL path segment — the value a
    ``fetch_ci_logs(run_id=…)`` call (host-side or by an agent that has the
    tool) accepts to re-read the job log.
    """
    return list(dict.fromkeys(_RUN_ID_RE.findall(failing_summary or "")))


def extract_advisory_ids(failing_summary: str) -> list[str]:
    """Return the unique advisory/CVE identifiers named in *failing_summary*.

    Ids are canonicalised (GHSA prefix uppercased, hex suffix lowercased;
    others uppercased) and sorted for determinism so the spawned spec is
    stable across passes (spec content feeds the ticket-content dedup).
    """
    canon: list[str] = []
    for adv in _ADVISORY_ID_RE.findall(failing_summary or ""):
        adv = "GHSA" + adv[4:].lower() if adv[:4].upper() == "GHSA" else adv.upper()
        if adv not in canon:
            canon.append(adv)
    return sorted(canon)


def advisory_dedup_label(advisory_ids: list[str]) -> str:
    """Return the ``ci_cve:`` ticket label for a set of advisory/CVE ids.

    The ids are canonicalised exactly like :func:`extract_advisory_ids`
    (GHSA prefix uppercased + hex suffix lowercased, others uppercased) and
    sorted, so any failing run naming the same advisory yields the same
    label regardless of the order/case it appears in and regardless of the
    check names that surfaced it.  The check-name-keyed ``ci_fp:`` label
    cannot match two runs that hit the same CVE under different check sets,
    so out-of-scope spawns would each get a sibling fix ticket that
    rewrites the same ``.trivyignore`` entry; this label gives
    ``resolve_existing_fix`` the stable same-CVE match to reuse instead
    (three PRs churning the one CVE-2026-97054 ignore within 3h, 2026-11-19).
    """
    canon: list[str] = []
    for adv in advisory_ids:
        adv = "GHSA" + adv[4:].lower() if adv[:4].upper() == "GHSA" else adv.upper()
        if adv not in canon:
            canon.append(adv)
    key = "|".join(sorted(canon))
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]
    return f"ci_cve:{digest}"


def build_concrete_remediation(failing_summary: str) -> str:
    """Build a deterministic ``Concrete remediation`` block for an
    out-of-scope spawned fix ticket, extracted from the failing run log.

    The ci_fix pass already fetched the failing run's log (the spawning
    agent has ``fetch_ci_logs``).  Its implement stage does not — it runs in
    a network-isolated sandbox and cannot re-fetch the log — so the spawned
    spec must carry what this pass already knows instead of falling back to
    "depends on which CVE Trivy reports" (ci-fix gap
    ``ci-fix-out-of-scope-spec-embeds-concrete-remediation``).  The block
    names the failing run id(s) (for ``fetch_ci_logs(run_id=…)``), the
    advisory/CVE id(s) the log reports, and the concrete remediation target
    for the two dominant image-scan classes (Dockerfile OS package vs
    dependency pin).  Returns "" when there is nothing to extract (no run id
    and no advisory id — e.g. a pure lint failure).
    """
    run_ids = extract_run_ids(failing_summary)
    advisory_ids = extract_advisory_ids(failing_summary)
    if not (run_ids or advisory_ids):
        return ""
    urls_by_id: dict[str, str] = {}
    for m in _RUN_URL_RE.finditer(failing_summary or ""):
        url_run_id = _RUN_ID_RE.search(m.group(0))
        if url_run_id is not None:
            urls_by_id.setdefault(url_run_id.group(1), m.group(0))
    parts = [
        CONCRETE_REMEDIATION_HEADING,
        "",
        (
            "_Deterministically extracted from the failing run's log — this "
            "is the concrete target to fix. Use `fetch_ci_logs(run_id=…)` "
            "only if you need more context than the excerpt below._"
        ),
        "",
    ]
    if run_ids:
        parts.append("**Failing run id(s) — pass to `fetch_ci_logs(run_id=…)`:**")
        for run_id in run_ids:
            line = f"- `{run_id}`"
            if run_id in urls_by_id:
                line += f" — {urls_by_id[run_id]}"
            parts.append(line)
    if advisory_ids:
        parts.extend(["", "**Advisory/CVE id(s) reported in the failing log:**"])
        parts.extend(f"- `{adv}`" for adv in advisory_ids)
    parts.extend(
        [
            "",
            (
                "**Required change:** resolve the advisory id(s) above where "
                "the log names them. When the failing step is a container image "
                "scan (Trivy) on the Dockerfile base image's OS packages, add "
                "the fixed package version to the Dockerfile's "
                "`apt ... --only-upgrade` list; when it is a dependency pin, "
                "run `uv lock --upgrade-package <pkg>` (or the package-manager "
                "equivalent) to the fixed version. The `## Failing run "
                "evidence` block below carries the exact installed-versions "
                "lines."
            ),
        ]
    )
    return "\n".join(parts)


CONCRETE_REMEDIATION_HEADING = "## Concrete remediation from the failing run"


def _build_compact_failing_summary(
    failing: list[dict[str, Any]],
    log_text: str = "",
    alerts: list[dict[str, Any]] | None = None,
    changed_paths: set[str] | None = None,
    max_chars: int = 2000,
) -> str:
    """Build a bounded, compact failure digest for late compact-summary iterations.

    Unlike :func:`_build_failing_summary` — which inlines the full (capped)
    log window plus every annotation and alert — this keeps only:

      * the pass/fail check headers (so the agent can still compare scope),
      * a short summary per failing check,
      * a bounded "key error signatures" section (the first annotations and
        alerts — the failure-relevant path:line hunks),
      * a short first-error window of the job log.

    The result is then clipped to *max_chars* so each late-iteration tool
    result contributes O(1) context instead of re-sending a full summary on
    every turn.  *max_chars* <= 0 falls back to the full summary (compacting
    disabled).
    """
    if max_chars <= 0:
        return _build_failing_summary(failing, log_text, alerts, changed_paths)

    lines: list[str] = [
        (
            "**CI still failing — compact summary "
            "(full logs available via fetch_ci_logs)**"
        ),
        "",
    ]
    for chk in failing:
        indicator = _check_indicator(chk.get("conclusion", "failure"))
        name = chk.get("name", "?")
        lines.append(f"## {indicator} {name}")
        if chk.get("summary"):
            lines.append(f"Summary: {_clip_text(str(chk['summary']), 160)}")
    lines.append("")

    # Annotations are the failure-relevant hunks (path:line:message).
    ann_lines = _collect_annotation_lines(failing)
    lines.extend(
        _render_bounded_signatures(
            "**Key error signatures (annotations):**",
            ann_lines,
            10,
            "annotation(s)",
        )
    )

    alert_lines = _collect_alert_lines(alerts, changed_paths)
    lines.extend(
        _render_bounded_signatures(
            "**Key error signatures (code-scanning alerts):**",
            alert_lines,
            10,
            "alert(s)",
        )
    )

    if log_text:
        # The forge already windows each job log on the first failure
        # marker, so the HEAD of the concatenated text carries the first
        # error(s) — keep that and drop the bulk of the window.
        lines.append("**First error window:**")
        lines.append("```")
        lines.append(_clip_text(log_text, 600))
        lines.append("```")
        lines.append("")

    body = "\n".join(lines)
    if len(body) > max_chars:
        body = head_tail_keep(body, max_chars, label="failure summary")
    return body


def _only_codeql_failing(failing: list[dict[str, Any]]) -> bool:
    """Return True when every failing check is CodeQL code-scanning.

    A check is CodeQL-related when its name contains one of the known
    CodeQL check-name substrings (case-insensitive).  Returns False
    when *failing* is empty (no failures → nothing to triage) or when
    any non-CodeQL check is failing alongside.
    """
    if not failing:
        return False
    for chk in failing:
        name = (chk.get("name") or "").lower()
        if not any(token in name for token in _CODQL_CHECK_NAMES):
            return False
    return True


def _ci_failure_fingerprint(
    failing_summary: str,
    repo_id: str,
    head_sha: str = "",
) -> str:
    """Compute a stable hex fingerprint for a CI failure.

    The fingerprint is derived from *failing_summary* up to the
    ``**Job logs:**`` marker (exclusive), or the first 2000 characters
    when there is no marker.  The marker-trimmed summary is combined
    with *repo_id* and *head_sha* (the branch's current HEAD commit)
    and hashed with SHA-256; the first 16 hex digits become the
    fingerprint.

    Including *head_sha* ensures that a rebased branch (which triggers
    a fresh CI run) produces a different fingerprint even when the
    failure content is identical — preventing the consecutive-identical
    backstop from re-blocking a ticket whose branch has been refreshed
    against current main.
    """
    marker = "**Job logs:**"
    idx = failing_summary.find(marker)
    if idx != -1:
        core_summary = failing_summary[:idx].rstrip()
    else:
        core_summary = failing_summary[:2000]
    data = f"{repo_id}\n{head_sha}\n{core_summary}"
    return hashlib.sha256(data.encode("utf-8")).hexdigest()[:16]


def _normalize_ci_failure_reason(
    failing: list[dict[str, Any]], failing_summary: str = ""
) -> str:
    """Compute a stable, deterministic normalized-reason key for a CI failure.

    The key strips transient detail — job-log output, file paths, line
    numbers, timestamps — so that genuinely recurring failure modes
    (e.g. "ruff check on every ticket") cluster under the same key
    across different tickets and commits.

    The algorithm:
    1. Joins the sorted failing check names into a namespaces prefix.
    2. Takes the summary text up to (but excluding) the ``**Job logs:**``
       marker — the structured part.
    3. Strips annotation lines (``path:line: message``) and timestamps.
    4. Returns the first 16 hex digits of the SHA-256 hash of the result.
    """
    names = sorted(chk.get("name", "unknown") for chk in failing)
    names_key = "|".join(names)

    marker = "**Job logs:**"
    idx = failing_summary.find(marker)
    core = failing_summary[:idx].rstrip() if idx != -1 else failing_summary[:2000]

    # Strip per-ticket transient detail from annotations — file paths and
    # line numbers — while preserving the error message, so that genuinely
    # different root causes (e.g. mypy "Incompatible types" vs "unused
    # variable") produce distinct keys.  The annotation messages are the
    # diagnostic signal; the file:line prefix is the noise.
    core = re.sub(r"\n\s*- \[.*?\] .*?:\d+: ", "\n- ", core)
    core = re.sub(r"\[.*?\] .*?:\d+: ", "", core)
    # Strip ISO-8601 timestamps and run IDs (e.g. "run 1234567890").
    core = re.sub(
        r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?",
        "",
        core,
    )
    core = re.sub(r"run \d{8,}", "", core)
    # Collapse whitespace for stability.
    core = re.sub(r"\s+", " ", core).strip()

    combined = f"{names_key}\n{core}"
    return hashlib.sha256(combined.encode("utf-8")).hexdigest()[:16]


def _detect_merge_conflict(
    ticket_id: str,
    repo_dir: str,
    target: str,
    pr: dict[str, Any] | None,
) -> str | None:
    """Check whether a PR branch has merge conflicts with its target branch.

    Uses the forge's ``mergeable_state`` field (``"dirty"`` = conflicts).
    When *pr* is ``None`` or *mergeable_state* is absent / not ``"dirty"``,
    returns ``None`` (no conflict detected — proceed normally).

    On detection, attempts a local ``git merge`` to identify the specific
    conflicting files so the block note can list them.  The merge attempt
    is best-effort — if it fails the block note still contains clear
    instructions to manually rebase.

    Returns:
        A block-reason string ready for ``Outcome(State.BLOCKED, ...)``,
        or ``None`` when no merge conflict is detected.
    """
    if pr is None:
        return None

    mergeable_state = pr.get("mergeable_state")
    if mergeable_state != "dirty":
        return None

    # Attempt to identify the specific conflicting files.
    conflicting = _conflicting_files_via_merge(Path(repo_dir), f"origin/{target}")

    if conflicting:
        files_list = "\n".join(f"  - `{f}`" for f in conflicting)
        return (
            f"Merge conflict detected — the PR branch conflicts with "
            f"`{target}` in the following file(s):\n\n{files_list}\n\n"
            f"CI cannot be fixed until the branch is rebased, so the ticket "
            f"is handed to the rebase agent. No operator action is needed "
            f"unless the rebase agent itself reports failure."
        )
    else:
        return (
            f"Merge conflict detected — the PR branch has conflicts "
            f"with `{target}` but the conflicting files could not be "
            f"determined. CI cannot be fixed until the branch is rebased, "
            f"so the ticket is handed to the rebase agent. No operator "
            f"action is needed unless the rebase agent itself reports failure."
        )


def _conflicting_files_via_merge(repo: Path, merge_target: str) -> list[str]:
    """Attempt a ``git merge`` and return unresolvable file paths.

    Runs ``git merge --no-commit --no-ff <merge_target>``, then collects
    unmerged paths via :func:`git_ops.conflicted_files`.  Aborts the merge
    and resets the working tree afterward regardless of outcome.

    Best-effort: returns ``[]`` on any failure (clean tree, merge succeeded
    unexpectedly, network error, etc.) so the caller can still produce a
    useful block note without the file list.
    """
    try:
        cmd = [
            "git",
            "-C",
            str(repo),
            "merge",
            "--no-commit",
            "--no-ff",
            merge_target,
        ]
        subprocess.run(
            cmd,
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
        # Collect unmerged paths while the tree is still in conflict state.
        conflicted = git_ops.conflicted_files(repo)
        # Always clean up — abort the merge and reset the working tree.
        with contextlib.suppress(Exception):
            abort_cmd = ["git", "-C", str(repo), "merge", "--abort"]
            subprocess.run(
                abort_cmd,
                check=False,
                capture_output=True,
                text=True,
                timeout=10,
            )
        with contextlib.suppress(Exception):
            reset_cmd = ["git", "-C", str(repo), "reset", "--hard", "HEAD"]
            subprocess.run(
                reset_cmd,
                check=False,
                capture_output=True,
                text=True,
                timeout=10,
            )
        return conflicted
    except Exception:
        return []


class _FailingContext(NamedTuple):
    """Data the counter/agent phases need once CI is confirmed failing."""

    repo_dir: str
    branch: str
    failing_summary: str
    failing: list[dict[str, Any]] = []
    alerts: list[dict[str, Any]] = []
    changed_paths: set[str] = set()
    alerts_unreadable: bool = False
    head_sha: str = ""
    failing_run_ids: list[int] = []
    failing_run_urls: list[str] = []


# Stable prefix of the block note emitted when a PR's CI failure is
# pre-existing on the target branch.  ``upstream_ci_recovery_runner`` keys
# on this literal to find parked tickets, so it must not be reworded
# without updating the runner (and vice-versa).
UPSTREAM_CI_BLOCK_MARKER = "Upstream CI breakage detected"


def _current_target_head_sha(forge: Any, target: str) -> str | None:
    """Head SHA of *target* as the forge currently sees it.

    Resolves against the forge's latest workflow runs — a network-backed,
    forge-authed read of the branch tip — rather than a workspace clone's
    ``refs/remotes/origin/<target>`` ref.  A resumed ticket's clone can be
    pinned to the commit captured when it was parked; re-reading that stale
    ref would re-evaluate an already-superseded failure and re-block the
    ticket even after the target branch has advanced to a green tip.  The
    forge API lists runs newest-first, so the first run's ``head_sha`` is
    the latest commit on the branch that has CI at all — exactly what the
    ``upstream_ci_recovery`` pass resolves, keeping guard and recovery in
    agreement.  ``None`` when the branch has no runs or the lookup fails
    (the caller then falls back to the local remote-tracking ref).
    """
    try:
        runs = forge.list_workflow_runs(branch=target)
    except Exception:
        return None
    for run in runs:
        sha = run.get("head_sha")
        if sha:
            return str(sha)
    return None


def _check_upstream_ci_breakage(
    ticket_id: str,
    settings: Any,
    repo_config: Any,
    repo_dir: str,
    failing: list[dict[str, Any]],
    *,
    ticket_source: str | None = None,
) -> str | None:
    """Check whether the PR's CI failures also exist on the target branch.

    Compares failing check names between the PR branch and the target
    branch's latest commit.  When the SAME check names are failing on
    both, the failure is upstream (pre-existing on the target branch) and
    the PR's changes are not the cause — the ci-fix agent should not burn
    cycles trying to fix it.

    Returns a block-reason string when upstream breakage is detected, or
    ``None`` when the target branch is green, has no CI configured, or
    the target SHA cannot be resolved (in which case we fall through to
    the normal ci-fix path).

    A ticket whose *ticket_source* is ``"ci"`` is exempt: it was filed BY
    the target-branch CI monitor to fix that very breakage, so parking it
    on "fix the target branch first" is a deadlock — nothing else will.
    The ``CI failure: Release image on main`` ticket on robotsix-chat
    (2026-08-26) sat BLOCKED behind the failure it existed to fix.

    Tickets that ARE parked here are resumed automatically by
    ``agents/runners/upstream_ci_recovery_runner`` once the target branch
    is green again; the block note carries :data:`UPSTREAM_CI_BLOCK_MARKER`
    so that pass can find them.
    """
    from ..config.repos import target_branch_for
    from ..scm.forge import get_forge
    from ..scm.vcs import git_ops

    # 0. A CI-monitor ticket exists to repair the target branch; the
    #    upstream guard must never turn it away from its own job.
    if ticket_source is not None and str(ticket_source) == "ci":
        _log.info(
            "%s: source=ci ticket targets the upstream breakage itself — "
            "skipping upstream CI breakage check",
            ticket_id,
        )
        return None

    # 1. Get the target branch name.
    target = target_branch_for(settings, repo_config)

    # 2. Build the forge and resolve the target branch's CURRENT head.
    #    Resolve from the forge (network, forge-authed) rather than the
    #    workspace clone's remote-tracking ref: a resumed ticket's clone
    #    can be pinned to the commit captured when it was parked, so the
    #    stale ref would re-evaluate an already-superseded failure and
    #    re-block the ticket forever even after the target went green
    #    (robotsix-board main advanced 7fc8e9d4 -> 53000db1, 2026-09-03,
    #    yet the block kept citing the stale 7fc8e9d4).  Fall back to the
    #    local ref only when the forge yields no head.
    try:
        forge = get_forge(settings, repo_config=repo_config)
    except Exception:
        _log.warning(
            "%s: could not build forge for target branch '%s' — "
            "skipping upstream CI breakage check",
            ticket_id,
            target,
        )
        return None

    target_sha = _current_target_head_sha(forge, target)
    if target_sha is None:
        try:
            target_sha = git_ops.remote_branch_sha(Path(repo_dir), target)
        except Exception:
            _log.warning(
                "%s: could not resolve target branch SHA for '%s' — "
                "skipping upstream CI breakage check",
                ticket_id,
                target,
            )
            return None
    if target_sha is None:
        _log.info(
            "%s: target branch '%s' head unresolved — skipping upstream check",
            ticket_id,
            target,
        )
        return None

    # 3. Check CI status on the target branch's CURRENT head.
    try:
        target_ci = forge.commit_ci_conclusion(sha=target_sha)
    except Exception:
        _log.warning(
            "%s: commit_ci_conclusion failed for target branch '%s' "
            "(%s) — skipping upstream check",
            ticket_id,
            target,
            target_sha,
        )
        return None

    if target_ci is None:
        _log.info(
            "%s: no CI status available for target branch '%s' (%s) — "
            "skipping upstream check",
            ticket_id,
            target,
            target_sha,
        )
        return None

    target_conclusion = target_ci.get("conclusion")
    if target_conclusion != "failure":
        # Target branch CI is green/pending/unknown — the PR's failures
        # are not upstream.
        return None

    # 4. Compare failing check names.
    target_failing = target_ci.get("failing", [])
    target_failing_names = {
        chk.get("name", "") for chk in target_failing if chk.get("name")
    }
    pr_failing_names = {chk.get("name", "") for chk in failing if chk.get("name")}

    common = target_failing_names & pr_failing_names
    if not common:
        return None

    # 5. Same checks failing on both — upstream breakage.
    common_list = sorted(common)
    check_names = ", ".join(common_list)
    return (
        f"{UPSTREAM_CI_BLOCK_MARKER}: the following check(s) are failing "
        f"on both this PR **and** the target branch `{target}` "
        f"({target_sha[:8]}): {check_names}. "
        f"The target branch CI is broken — this PR's changes are not the cause. "
        f"This ticket resumes automatically once `{target}` is green again "
        f"(upstream_ci_recovery pass); resume it by hand to retry sooner."
    )


# Tokens that identify a check name as a repo-level code/test gate.  A PR
# whose diff provably cannot influence such a gate (it changes only non-code
# paths) is treated as pre-existing debt owned by the repo-level fix chain
# instead of being parked behind a per-ticket ``ci_fix_dependency`` fix.
_CODE_GATE_TOKENS = (
    "test",
    "type",
    "mypy",
    "pyright",
    "ruff",
    "lint",
    "dependency",
    "deps",
    "deptry",
    "coverage",
)
# File-type linter / docs / prose / link checker tokens: when a failing check
# name carries one of these, the diff may be the check's own subject (a docs
# or YAML linter), so the predicate must NOT treat it as a code gate.
_FILE_TYPE_LINTER_TOKENS = (
    "markdown",
    "md",
    "prose",
    "vale",
    "style",
    "yaml",
    "toml",
    "json",
    "spell",
    "codespell",
    "link",
    "lychee",
    "docs",
)
# Non-code path basenames/extensions that can never influence a code/test
# gate.  Anything not matching (``src/**``, ``tests/**``, ``pyproject.toml``,
# ``uv.lock``, ``.github/**``, ``.pre-commit-config.yaml``, ``config/**``,
# mixed diffs) fails the allowlist and keeps today's spawn/park behavior.
_NON_CODE_BASENAMES = frozenset(
    {
        "Makefile",
        "makefile",
        "GNUmakefile",
        "README",
        "LICENSE",
        "SECURITY",
        "AGENT",
        "CONTRIBUTING",
        "CHANGELOG",
        "CODE_OF_CONDUCT",
        "CODEOWNERS",
    }
)
_NON_CODE_SUFFIXES = (".mk", ".md", ".markdown", ".rst")
_NON_CODE_PREFIXES = (".robotsix-mill/", "docs/")


def diff_unrelated_to_checks(
    changed_paths: Iterable[str], failing: list[dict[str, Any]]
) -> bool:
    """Whether *changed_paths* provably cannot influence the *failing* checks.

    Pure and conservative (no I/O, no LLM): returns ``True`` only when every
    non-empty failing check name is a repo-level code/test gate AND every
    changed path matches the non-code allowlist — i.e. the PR's one-file,
    non-code diff (a Makefile edit, a periodic-agent prompt YAML, a doc, a
    README) cannot influence the shared ``python-ci`` ``Tests`` /
    ``Dependency audit (SARIF)`` red that is failing on ``main``.

    Anything ambiguous falls back to ``False`` (keep today's spawn/park) — a
    false positive is the dangerous direction because it would silently
    detach a genuinely related diff from its fix chain.
    """
    paths = [p.strip() for p in (changed_paths or []) if p and p.strip()]
    names = {str(ch.get("name", "")).strip() for ch in (failing or [])}
    names = {n for n in names if n}
    if not paths or not names:
        return False

    # Repo-level code/test gate check: every failing check must be a code
    # gate (contains a code token) and not a file-type linter / docs / prose
    # check (which the diff itself may be the subject of).
    for name in names:
        low = name.lower()
        if not any(token in low for token in _CODE_GATE_TOKENS):
            return False
        if any(token in low for token in _FILE_TYPE_LINTER_TOKENS):
            return False

    # Non-code allowlist: every changed path must match at least one rule.
    for path in paths:
        basename = path.rsplit("/", 1)[-1]
        if (
            basename in _NON_CODE_BASENAMES
            or basename.startswith(
                (
                    "README",
                    "LICENSE",
                    "SECURITY",
                    "AGENT",
                    "CONTRIBUTING",
                    "CHANGELOG",
                    "CODE_OF_CONDUCT",
                    "CODEOWNERS",
                )
            )
            or path.endswith(_NON_CODE_SUFFIXES)
            or path.startswith(_NON_CODE_PREFIXES)
        ):
            continue
        return False

    return True


def unrelated_diff_park_note(
    changed_paths: Iterable[str], failing: list[dict[str, Any]]
) -> str:
    """One-line park note for a diff unrelated to the failing code/test gates.

    Begins with :data:`UPSTREAM_CI_BLOCK_MARKER` so the
    ``upstream_ci_recovery_runner`` (which keys on that literal) auto-resumes
    the parked ticket once the target branch is green again.  Names the
    failing check(s) and the non-code path(s) so the decision is surfaced for
    manual review rather than being a silent block.
    """
    names = ", ".join(
        sorted(
            {
                str(ch.get("name", "")).strip()
                for ch in (failing or [])
                if ch.get("name")
            }
        )
    )
    paths = ", ".join(sorted(p for p in (changed_paths or []) if p and p.strip()))
    return (
        f"{UPSTREAM_CI_BLOCK_MARKER}: the failing check(s) ({names}) are "
        "repo-level code/test gates this ticket's diff cannot influence — "
        f"it changes only non-code path(s) ({paths}). Treated as pre-existing "
        "debt owned by the repo-level fix chain; auto-resumes "
        "(upstream_ci_recovery) when the target branch is green again."
    )


# Deterministic signal that an OUT_OF_SCOPE verdict attributes the failure
# to the CI *environment* (runner/toolchain drift — e.g. a hosted-runner
# image upgrade to a JDK the repo's pinned Gradle wrapper cannot use) rather
# than to the ticket's diff.  The stage only accepts such a verdict after it
# has consulted the target branch's latest CI run for the same check; the
# classifier keys on the environment/toolchain vocabulary in the verdict's
# reason text.  Deliberately toolchain-specific so a verdict about code debt
# (e.g. an out-of-diff CodeQL alert) never matches and stays on today's path.
_ENV_DRIFT_RE = re.compile(
    r"(?:github-?hosted|hosted|ci )?runner"
    r"|runner (?:image|now defaults|version|upgrade)"
    r"|ubuntu-?(?:latest|2[0-9]|24|22)"
    r"|\bjava\b|java\s+[0-9]+|jdk-?[0-9]+"
    r"|\bgradle\b|gradle[ -]wrapper"
    r"|\bxcode\b|node(?:js)?\s+[0-9]+"
    r"|pre-?installed|\btoolchain\b"
    r"|environment[ -]drift|environment-wide"
)


def is_environment_drift_attribution(reason: str) -> bool:
    """Whether an OUT_OF_SCOPE *reason* attributes the failure to the CI
    environment (runner image / pre-installed toolchain drift) rather than
    the ticket's diff.

    Pure deterministic text matching over the verdict's reason — no LLM, no
    I/O.  Conservative-by-construction is fine: a false negative simply keeps
    today's behaviour (the verdict is recorded on the agent's reasoning
    alone), whereas a false positive only ever triggers an extra, read-only
    forge consultation of the target branch before the verdict is recorded.
    """
    return bool(_ENV_DRIFT_RE.search((reason or "").lower()))


def confirm_failure_on_target(
    settings: Any,
    repo_config: Any,
    repo_dir: str,
    failing: list[dict[str, Any]],
    *,
    target: str,
) -> tuple[bool, str]:
    """Consult the target branch's latest CI run for the PR's failing checks.

    The ci-fix sandbox cannot list main's workflow runs (its ``gh`` is
    unauthenticated), so an OUT_OF_SCOPE verdict attributed to environment
    drift used to rest on inference alone.  This helper gives the stage a
    host-side, forge-authenticated read path: it resolves the target branch's
    current head from the forge's latest workflow runs and aggregates that
    commit's CI conclusion, then checks whether the SAME check name(s) the PR
    is failing on also fail there — the same signal ``_check_upstream_ci_breakage``
    relies on.

    Returns ``(confirmed, evidence)``:

    * ``(True, ...)`` when the target branch's head CI fails at least one of
      the PR's failing check names — the failure is environment-wide, so the
      caller may record the OUT_OF_SCOPE verdict and park on the shared fix.
    * ``(False, reason)`` when the target is green/pending, has no CI status,
      cannot be resolved, or the consultation itself fails — the caller MUST
      NOT record an out-of-scope verdict on that evidence alone.

    *evidence* is a one-line human-readable summary for the ticket history.
    """
    from ..scm.forge import get_forge

    pr_names = {chk.get("name", "") for chk in failing if chk.get("name")}

    try:
        forge = get_forge(settings, repo_config=repo_config)
    except Exception:
        return False, "could not build forge to consult target CI"

    target_sha = _current_target_head_sha(forge, target)
    if target_sha is None:
        try:
            target_sha = git_ops.remote_branch_sha(Path(repo_dir), target)
        except Exception:
            return False, f"`{target}` head could not be resolved"

    if target_sha is None:
        return False, f"`{target}` head could not be resolved"

    try:
        target_ci = forge.commit_ci_conclusion(sha=target_sha)
    except Exception:
        return False, f"failed to read CI conclusion for `{target}` ({target_sha[:8]})"

    if target_ci is None:
        return False, f"no CI status available for `{target}` ({target_sha[:8]})"

    conclusion = target_ci.get("conclusion")
    if conclusion != "failure":
        return (
            False,
            f"`{target}` head {target_sha[:8]} CI is {conclusion or 'unknown'}",
        )

    target_failing = {
        chk.get("name", "") for chk in target_ci.get("failing", []) if chk.get("name")
    }
    common = sorted(pr_names & target_failing)
    if not common:
        other = ", ".join(sorted(target_failing)) or "(none)"
        return (
            False,
            f"`{target}` head {target_sha[:8]} is red on different check(s): {other}",
        )
    return True, (
        f"`{target}` head {target_sha[:8]} fails the same check(s): "
        + ", ".join(common)
    )


def target_head_green(
    settings: Any,
    repo_config: Any,
    repo_dir: str,
    failing: list[dict[str, Any]],
    *,
    target: str,
) -> tuple[bool, str]:
    """Return ``(True, evidence)`` when *target*'s head CI is green.

    Positive, host-side evidence that a fix has already landed on the
    target branch (``origin/main``): the branch tip's latest CI conclusion
    is ``success``, so every check — including the *failing* check(s) this
    ticket was raised for — passes on main.  Callers use this to close an
    out-of-scope ci-fix ticket (and its parked chain) as no-change-needed
    instead of parking behind a stale fix ticket that may be stuck BLOCKED
    on an "unverified already fixed" loop.

    Returns ``(False, reason)`` when the head is red/pending/unresolvable,
    has no CI status, or the consultation itself fails — a caller must only
    close a ticket as no-change on solid green evidence, never on "can't
    tell".
    """
    from ..scm.forge import get_forge

    names = ", ".join(
        sorted({chk.get("name", "") for chk in failing if chk.get("name")})
    )
    try:
        forge = get_forge(settings, repo_config=repo_config)
    except Exception:
        return False, "could not build forge to consult target CI"

    target_sha = _current_target_head_sha(forge, target)
    if target_sha is None:
        try:
            target_sha = git_ops.remote_branch_sha(Path(repo_dir), target)
        except Exception:
            return False, f"`{target}` head could not be resolved"
    if target_sha is None:
        return False, f"`{target}` head could not be resolved"

    try:
        target_ci = forge.commit_ci_conclusion(sha=target_sha)
    except Exception:
        return False, (
            f"failed to read CI conclusion for `{target}` ({target_sha[:8]})"
        )
    if target_ci is None:
        return False, f"no CI status available for `{target}` ({target_sha[:8]})"

    conclusion = target_ci.get("conclusion")
    if conclusion == "success":
        base = f"`{target}` head {target_sha[:8]} CI is green"
        return True, f"{base} (failing check(s): {names})" if names else base
    return False, f"`{target}` head {target_sha[:8]} CI is {conclusion or 'unknown'}"
