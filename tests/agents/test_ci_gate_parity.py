"""Tests for :mod:`robotsix_mill.agents.ci_gate_parity`."""

from __future__ import annotations

import contextlib
from pathlib import Path

from robotsix_mill.agents import ci_gate_parity
from robotsix_mill.agents.ci_gate_parity import (
    INLINE_CONSISTENCY_CHECK,
    UNWIRED_SHARED_SCRIPT,
    audit_ci_gate_parity,
    make_ci_gate_parity_tool,
)
from robotsix_mill.agents.tool_registry import ToolRegistry


def _write_workflow(repo_dir: Path, name: str, content: str) -> Path:
    wf_dir = repo_dir / ".github" / "workflows"
    wf_dir.mkdir(parents=True, exist_ok=True)
    path = wf_dir / name
    path.write_text(content, encoding="utf-8")
    return path


def _write_scripts_check(repo_dir: Path, content: str) -> Path:
    scripts_dir = repo_dir / "scripts"
    scripts_dir.mkdir(parents=True, exist_ok=True)
    path = scripts_dir / "check"
    path.write_text(content, encoding="utf-8")
    return path


# A GATES manifest that wires other gates but NOT ``check_foo.py``.
GATES_DEFAULT = (
    "#!/usr/bin/env bash\n"
    "set -euo pipefail\n"
    "GATES=(\n"
    '  "ruff check|uv run ruff check ."\n'
    '  "version consistency|uv run python scripts/check_version_consistency.py"\n'
    ")\n"
)


# ---------------------------------------------------------------------------
# no GATES manifest → no findings
# ---------------------------------------------------------------------------


def test_no_scripts_check_no_findings(tmp_path):
    content = (
        "name: CI\n"
        "on: [push]\n"
        "jobs:\n"
        "  tests:\n"
        "    steps:\n"
        "      - name: Run checks\n"
        "        run: uv run python scripts/check_foo.py\n"
    )
    _write_workflow(tmp_path, "ci.yml", content)

    assert audit_ci_gate_parity(tmp_path) == []


# ---------------------------------------------------------------------------
# unwired shared script
# ---------------------------------------------------------------------------


def test_unwired_shared_script_detected(tmp_path):
    """A uses:-only step before the run step must not skew line attribution."""
    content = (
        "name: CI\n"
        "on: [push]\n"
        "jobs:\n"
        "  tests:\n"
        "    steps:\n"
        "      - uses: actions/checkout@v4\n"
        "      - name: Run checks\n"
        "        run: |\n"
        "          uv run python scripts/check_foo.py\n"
        "          uv run ruff check .\n"
    )
    _write_workflow(tmp_path, "ci.yml", content)
    _write_scripts_check(tmp_path, GATES_DEFAULT)

    findings = audit_ci_gate_parity(tmp_path)

    unwired = [f for f in findings if f.kind == UNWIRED_SHARED_SCRIPT]
    assert len(unwired) == 1
    f = unwired[0]
    assert f.file == ".github/workflows/ci.yml"
    # The offending ``run:`` key is line 8 (line 6 is a uses:-only step).
    assert f.line == 8
    assert f.inline_check == "scripts/check_foo.py"
    assert f.suggested_script == "scripts/check_foo.py"
    assert "scripts/check" in f.message
    assert "GATES" in f.message


# ---------------------------------------------------------------------------
# inline consistency check
# ---------------------------------------------------------------------------


def test_inline_consistency_check_detected(tmp_path):
    content = (
        "name: CI\n"
        "on: [push]\n"
        "jobs:\n"
        "  version-check:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - name: Check version consistency\n"
        "        run: |\n"
        '          grep -oP "version=" pyproject.toml | sort -u\n'
    )
    _write_workflow(tmp_path, "ci.yml", content)
    _write_scripts_check(tmp_path, GATES_DEFAULT)

    findings = audit_ci_gate_parity(tmp_path)

    inline = [f for f in findings if f.kind == INLINE_CONSISTENCY_CHECK]
    assert len(inline) == 1
    f = inline[0]
    assert f.file == ".github/workflows/ci.yml"
    # The offending ``run:`` key is line 8 in the content above.
    assert f.line == 8
    assert "grep" in f.inline_check
    assert f.suggested_script == "scripts/check_version.py"
    assert "GATES" in f.message


# ---------------------------------------------------------------------------
# clean / no-finding cases
# ---------------------------------------------------------------------------


def test_clean_wired_script_no_findings(tmp_path):
    """A script present in BOTH the CI job and the GATES set is not a finding."""
    gates = 'GATES=(\n  "checks|uv run python scripts/check_foo.py"\n)\n'
    _write_scripts_check(tmp_path, gates)
    content = (
        "name: CI\n"
        "on: [push]\n"
        "jobs:\n"
        "  tests:\n"
        "    steps:\n"
        "      - name: Run checks\n"
        "        run: uv run python scripts/check_foo.py\n"
    )
    _write_workflow(tmp_path, "ci.yml", content)

    assert audit_ci_gate_parity(tmp_path) == []


def test_no_workflows_dir(tmp_path):
    _write_scripts_check(tmp_path, GATES_DEFAULT)
    assert audit_ci_gate_parity(tmp_path) == []


# ---------------------------------------------------------------------------
# tool registration + rendering
# ---------------------------------------------------------------------------


def test_make_tool_registers_in_registry(tmp_path):
    ToolRegistry._tools.pop("audit_ci_gate_parity", None)
    make_ci_gate_parity_tool(tmp_path)
    matches = [t for t in ToolRegistry.list_tools() if t.name == "audit_ci_gate_parity"]
    assert len(matches) == 1
    info = matches[0]
    assert info.category == "exploration"
    assert info.parameters == {}


def test_tool_returns_findings_text(tmp_path):
    content = (
        "name: CI\n"
        "on: [push]\n"
        "jobs:\n"
        "  tests:\n"
        "    steps:\n"
        "      - name: Run checks\n"
        "        run: uv run python scripts/check_foo.py\n"
    )
    _write_workflow(tmp_path, "ci.yml", content)
    _write_scripts_check(tmp_path, GATES_DEFAULT)

    tool = make_ci_gate_parity_tool(tmp_path)
    text = tool()
    assert "UNWIRED_SHARED_SCRIPT" in text
    assert ".github/workflows/ci.yml" in text
    assert "scripts/check_foo.py" in text


def test_tool_clean_repo_text(tmp_path):
    tool = make_ci_gate_parity_tool(tmp_path)
    assert "no CI↔local gate-parity drift" in tool()


# ── trace_stage child-span test ────────────────────────────────────────


def test_trace_stage_audit_ci_gate_parity_emits_span(tmp_path, monkeypatch):
    """audit_ci_gate_parity opens a child span named 'audit_ci_gate_parity'
    via trace_stage."""
    spans: list[str] = []

    @contextlib.contextmanager
    def fake_trace_stage(name):
        spans.append(name)
        yield

    monkeypatch.setattr(ci_gate_parity, "trace_stage", fake_trace_stage)
    tool = make_ci_gate_parity_tool(tmp_path)
    result = tool()
    assert "no CI↔local gate-parity drift" in result
    assert spans == ["audit_ci_gate_parity"]
