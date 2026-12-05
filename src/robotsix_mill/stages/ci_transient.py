"""Transient CI failure classifier and automatic re-run logic.

When CI fails, the ci-fix agent may produce an OUT_OF_SCOPE verdict.
Before spawning a blocking ``ci_fix_dependency`` ticket, we classify
the failure as transient (infrastructure flake: network reset,
buildkit boot timeout, runner shutdown, etc.) or deterministic
(lint/test/type error).  Transient failures get automatic CI re-runs
(up to a configurable limit) instead of spawning a fix ticket.
"""

from __future__ import annotations

import re
from typing import Any

# Compiled regex patterns that identify transient / infrastructure CI
# failures.  These are applied against the full failing_summary text,
# which includes check names, annotations, and job logs.
TRANSIENT_PATTERNS: list[re.Pattern[str]] = [
    # Network-level failures
    re.compile(r"ECONNRESET|ECONNREFUSED|econnreset|econnrefused", re.IGNORECASE),
    re.compile(r"connection reset by peer|connection refused", re.IGNORECASE),
    re.compile(r"TLS? handshake.*timeout|SSL.*error", re.IGNORECASE),
    # buildx / Docker infrastructure flakes
    re.compile(r"booting buildkit|cannot boot buildkit", re.IGNORECASE),
    re.compile(r"error pulling.*docker.*timeout", re.IGNORECASE),
    re.compile(
        r"Error response from daemon.*(?:pull|timeout|connection refused)",
        re.IGNORECASE,
    ),
    # Tool / action fetcher failures
    re.compile(r"setup-uv.*failed|astral-sh/setup-uv.*error", re.IGNORECASE),
    re.compile(
        r"Failed to download action|unable to download|download.*failed.*action",
        re.IGNORECASE,
    ),
    # GitHub Actions runner infrastructure failures
    re.compile(
        r"The runner.*has received a shutdown signal|runner.*lost communication",
        re.IGNORECASE,
    ),
    re.compile(r"runner.*is not healthy|runner.*unavailable", re.IGNORECASE),
    re.compile(
        r"The job was canceled|The operation was canceled|job was abandoned",
        re.IGNORECASE,
    ),
    # actions/upload-artifact: the blob upload succeeds and the final
    # FinalizeArtifact call gets a 403 from GitHub's storage intermediary —
    # pure infrastructure (mill main 2026-09-08 16:53Z: 8448 tests green,
    # the only red step; the CI-failure ticket then burned a 2 h implement
    # stall to conclude "no code change").
    re.compile(r"Failed to FinalizeArtifact", re.IGNORECASE),
    re.compile(
        r"Error from intermediary with HTTP status code (?:403|5\d\d)",
        re.IGNORECASE,
    ),
    # API rate limiting / server errors
    re.compile(r"API rate limit exceeded|secondary rate limit", re.IGNORECASE),
    re.compile(r"HTTP 5\d\d|502 Bad Gateway|503 Service", re.IGNORECASE),
    re.compile(r"500 Internal Server Error", re.IGNORECASE),
    # Transient package-manager fetch failures
    re.compile(
        r"(?:npm|pip|uv|apt-get|apk).*network.*unreachable",
        re.IGNORECASE | re.DOTALL,
    ),
    re.compile(
        r"Temporary failure resolving|Could not resolve host",
        re.IGNORECASE,
    ),
    # Runner / action-setup infra flakes.  A GitHub action-setup step that
    # dies fetching its version manifest or binary emits a bare
    # ``##[error]fetch failed`` marker, often on a different log line from
    # the ``Run <action>@<ref>`` group header — so a single-line
    # ``setup-uv.*failed`` pattern misses it.  Match the marker directly.
    re.compile(r"##\[error\][^\n]*fetch failed", re.IGNORECASE),
    re.compile(
        r"(?:astral-sh/setup-uv|actions/setup-python|actions/checkout)"
        r"[^\n]*(?:fetch failed|failed to download|unable to download)",
        re.IGNORECASE,
    ),
    # Action reference cannot be resolved (registry/manifest fetch flake).
    re.compile(r"Unable to resolve action", re.IGNORECASE),
    # The hosted runner lost communication with the GitHub Actions service.
    re.compile(r"lost communication with the server", re.IGNORECASE),
    # Rate limiting surfaced as an HttpError from the API/registry.
    re.compile(r"HttpError:\s*rate limit", re.IGNORECASE),
    # Docker Hub throttled / 5xx image pulls.
    re.compile(
        r"toomanyrequests|429 Too Many Requests|"
        r"received unexpected HTTP status:\s*5\d\d",
        re.IGNORECASE,
    ),
    # apt / PyPI mirror 5xx while installing packages.
    re.compile(
        r"(?:apt-get|apt|pip|uv|pypi|pythonhosted)[^\n]*"
        r"(?:HTTP error 5\d\d|5\d\d\s+(?:Server Error|Bad Gateway|"
        r"Service Unavailable))",
        re.IGNORECASE,
    ),
    # External link-checker (mkdocs htmlproofer / lychee) reporting an
    # upstream 5xx for a link OUTSIDE the ticket's diff — e.g. htmlproofer
    # prints "response code 504 means something's wrong" when slsa.dev
    # 504s.  A self-clearing upstream outage, not a diffable failure.
    re.compile(r"response code 5\d\d", re.IGNORECASE),
    # Generic upstream 5xx status phrase (e.g. a bare "504 Gateway Timeout")
    # not already anchored by the HTTP-5xx / "502 Bad Gateway" / "503
    # Service" patterns above.
    re.compile(
        r"\b5\d\d\s+(?:Bad Gateway|Service Unavailable|Gateway Time-?out)\b",
        re.IGNORECASE,
    ),
    # `npm audit` / `npm install` hitting a registry.npmjs.org 5xx — the
    # JS lint job surfaces this as "npm error code E503" or a bare 503 from
    # the registry host.  Throttling/outage on npm's side, self-clearing.
    re.compile(r"npm (?:error|warn)\b[^\n]*\bE?5\d\d\b", re.IGNORECASE),
    re.compile(r"registry\.npmjs\.org[^\n]*\b5\d\d\b", re.IGNORECASE),
]


# lychee link-checker transient signals.  A bare network/connection error
# (DNS/TLS/connection reset) or a request timeout on an EXTERNAL URL is a
# self-clearing upstream outage, NOT a broken link.  lychee prints these as
# ``✗ [ERR] <url> | Failed: Network error: error sending request for url`` or
# ``✗ [TIMEOUT] <url>`` (robotsix-mill-ros2 CI main 2026-10-06 20:49Z: the
# only failing pre-commit hook was lychee, with
# ``Failed: Network error: error sending request`` on contributor-covenant.org
# — the ticket then sat 6 days at human approval while the repo stayed red).
_LYCHEE_NETWORK_ERROR = re.compile(
    r"\[ERR\][^\n]*(?:Network error|error sending request|"
    r"error trying to connect|operation timed out|connection (?:reset|closed))"
    r"|\[TIMEOUT\]\s*https?://",
    re.IGNORECASE,
)
# A lychee failure carrying a concrete HTTP 4xx status (``[404]``/``[403]``/
# ``[410]`` …) IS deterministic — the link is genuinely broken/moved and a
# re-run will not fix it.  Its presence vetoes transient classification even
# when a network error is also reported for a different URL in the same run
# (keeps "a deterministic lychee failure still files" intact).
_LYCHEE_STATUS_ERROR = re.compile(r"\[\s*4\d\d\s*\]\s*https?://", re.IGNORECASE)

# Capture the failing external URL(s) from lychee ``[ERR]``/``[TIMEOUT]``
# lines so the out-of-scope ticket body can propose an exclude-list entry.
_LYCHEE_URL_LINE = re.compile(
    r"\[(?:ERR|TIMEOUT)\]\s*(https?://\S+)",
    re.IGNORECASE,
)


def is_transient_lychee_network_failure(failing_summary: str) -> bool:
    """Return ``True`` for a lychee network/timeout failure that is safe to re-run.

    True only when a lychee network error or timeout is present AND no link in
    the same run failed with a concrete HTTP 4xx status — i.e. the lychee
    failure is a self-clearing upstream outage, not a broken link that a
    re-run cannot fix.
    """
    if not _LYCHEE_NETWORK_ERROR.search(failing_summary):
        return False
    return not _LYCHEE_STATUS_ERROR.search(failing_summary)


def extract_lychee_failing_urls(failing_summary: str) -> list[str]:
    """Return the external URL(s) from lychee ``[ERR]``/``[TIMEOUT]`` lines.

    Order-preserving and de-duplicated.  Used to propose an exclude-list
    entry in the out-of-scope ticket body.
    """
    urls: list[str] = []
    for match in _LYCHEE_URL_LINE.finditer(failing_summary):
        url = match.group(1).rstrip("|").strip()
        if url and url not in urls:
            urls.append(url)
    return urls


def is_transient_ci_failure(
    failing_summary: str,
    failing: list[dict[str, Any]] | None = None,
) -> bool:
    """Return ``True`` when *failing_summary* matches a known transient pattern.

    The full *failing_summary* string (check names, annotations, and job
    logs) is searched; *failing* (the raw check dicts) is accepted for
    future use but currently ignored.
    """
    if is_transient_lychee_network_failure(failing_summary):
        return True
    return any(pattern.search(failing_summary) for pattern in TRANSIENT_PATTERNS)


# ---------------------------------------------------------------------------
# Deterministic per-URL linkcheck exclude remediation
# ---------------------------------------------------------------------------
#
# When the linkcheck job fails ONLY on external-host connection/timeout
# errors (a self-clearing upstream flake, see is_transient_lychee_network_failure),
# the deterministic ci-fix remediation is to append a documented per-URL
# ``--exclude`` to the ci.yml linkcheck job's EXISTING exclusion list — a
# well-scoped, additive workflow change (see refine.helpers._WF_ADDITIVE_RE)
# — instead of an ad-hoc split between 'exclude' and an 'out-of-scope' close
# that stalls the PR in human_mr_approval for hours.  These helpers edit the
# workflow text deterministically; the ci-fix stage decides WHEN to apply them.

_LYCHEE_TOKEN = re.compile(r"\blychee\b", re.IGNORECASE)


def _is_job_key_line(line: str) -> bool:
    """True for a GitHub Actions job-key line (``  linkcheck:`` @ 2-space indent).

    Jobs sit directly under ``jobs:`` at 2-space indent in the conventional
    layout; nested keys, attributes and step lines are deeper.  Returns
    False for anything else so a nested map key or list item never looks
    like a job boundary.
    """
    if len(line) - len(line.lstrip(" ")) != 2:
        return False
    stripped = line.strip()
    if not stripped or stripped.startswith("-"):
        return False
    return re.match(r"^[\w.-]+:\s*(?:#.*)?$", stripped) is not None


def _leading_indent(line: str) -> str:
    return line[: len(line) - len(line.lstrip())]


def linkcheck_exclude_pattern(url: str) -> str:
    r"""The lychee ``--exclude`` regex for *url* (anchored, regex-escaped).

    ``https://www.rfc-editor.org/rfc/rfc9110`` →
    ``^https://www\\.rfc-editor\\.org/rfc/rfc9110$`` — the per-URL pattern
    appended to the robotsix-standards linkcheck job exclusion list (PR #501).
    """
    return f"^{re.escape(url)}$"


def append_ci_linkcheck_excludes(
    workflow_text: str, urls: list[str]
) -> tuple[str, list[str]]:
    r"""Append a per-URL ``--exclude`` line for each *url* not already excluded.

    Locates the linkcheck job (the job whose ``run:`` block invokes
    ``lychee``) in a GitHub Actions workflow and inserts each new exclusion
    immediately after the job's last existing ``--exclude`` line, matching
    the multi-line continuation style (each entry on its own line ending in
    ``\\``) and prefixing a justification comment line.

    Returns ``(workflow_text, [])`` — no edit — when no linkcheck job with an
    extendable ``--exclude`` list can be located, or every URL is already
    excluded.  The empty second element signals "nothing appended" so the
    caller can fall back to the out-of-scope lychee suggestion instead of
    fabricating a new list or breaking a single-line lychee command.
    """
    if not urls:
        return workflow_text, []
    lines = workflow_text.splitlines()
    job_starts = [i for i, ln in enumerate(lines) if _is_job_key_line(ln)]
    for idx, start in enumerate(job_starts):
        end = job_starts[idx + 1] if idx + 1 < len(job_starts) else len(lines)
        block = "\n".join(lines[start:end])
        if not _LYCHEE_TOKEN.search(block):
            continue
        exclude_idxs = [i for i in range(start, end) if "--exclude" in lines[i]]
        if not exclude_idxs:
            # No existing exclusion list to extend — fall through so the
            # caller uses the out-of-scope lychee suggestion.
            return workflow_text, []
        last = exclude_idxs[-1]
        # Only safely extend the multi-line continuation style (each entry
        # on its own ``... \`` line).  A bare single-line lychee command
        # cannot be extended without risking a broken shell chain.
        if not lines[last].rstrip().endswith("\\"):
            return workflow_text, []
        indent = _leading_indent(lines[last])
        existing = " ".join(lines[i] for i in exclude_idxs)
        appended: list[str] = []
        insert_at = last + 1
        for url in urls:
            pattern = linkcheck_exclude_pattern(url)
            if pattern in existing:
                continue
            lines.insert(
                insert_at,
                f"{indent}# flaky external host ({url}) — ci_fix linkcheck exclude",
            )
            lines.insert(insert_at + 1, f"{indent}--exclude '{pattern}' \\")
            insert_at += 2
            appended.append(pattern)
        if not appended:
            return workflow_text, []
        text = "\n".join(lines)
        if workflow_text.endswith("\n"):
            text += "\n"
        return text, appended
    return workflow_text, []
