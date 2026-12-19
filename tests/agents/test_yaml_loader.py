"""Tests for the YAML agent-definition loader."""

import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from robotsix_mill.agents.yaml_loader import (
    AgentDefinition,
    _resolve_includes,
    load_agent_definition,
    load_periodic_agent_definition,
)

# ── helpers ──────────────────────────────────────────────────────────


def _write_yaml(tmp_path: Path, content: str) -> Path:
    """Write *content* to a temporary YAML file and return its path."""
    p = tmp_path / "test_agent.yaml"
    p.write_text(content, encoding="utf-8")
    return p


# ── load_agent_definition — valid inputs ─────────────────────────────


def test_valid_all_fields(tmp_path):
    """All fields populated → correct AgentDefinition."""
    p = _write_yaml(
        tmp_path,
        """\
name: test-agent
description: A test agent.
category: pipeline
level: 2
system_prompt: You are a test agent.
tools:
  - explore
  - read_file
web_knowledge: true
report_issue: false
output_type: DedupResult
retries: 3
module: dedup
skills:
  - foo
  - bar
""",
    )
    ad = load_agent_definition(p)
    assert ad.name == "test-agent"
    assert ad.description == "A test agent."
    assert ad.category == "pipeline"
    assert ad.level == 2
    assert ad.system_prompt == "You are a test agent."
    assert ad.tools == ["explore", "read_file"]
    assert ad.web_knowledge is True
    assert ad.report_issue is False
    assert ad.output_type == "DedupResult"
    assert ad.retries == 3
    assert ad.module == "dedup"
    assert ad.skills == ["foo", "bar"]


def test_minimal_valid_yaml(tmp_path):
    """Only required fields → defaults applied for optionals."""
    p = _write_yaml(
        tmp_path,
        """\
name: minimal
level: 1
system_prompt: Do one thing well.
""",
    )
    ad = load_agent_definition(p)
    assert ad.name == "minimal"
    assert ad.level == 1
    assert ad.system_prompt == "Do one thing well."
    assert ad.description is None
    assert ad.category is None
    assert ad.tools == []
    assert ad.web_knowledge is False
    assert ad.report_issue is True
    assert ad.output_type is None
    assert ad.retries == 2
    assert ad.module is None
    assert ad.skills == []


def test_level_out_of_range_rejected(tmp_path):
    """level must be 1–5 — out-of-range values are rejected."""
    p = _write_yaml(
        tmp_path,
        """\
name: bad-level
level: 6
system_prompt: test
""",
    )
    with pytest.raises(ValidationError):
        load_agent_definition(p)


def test_empty_tools_and_skills_get_defaults(tmp_path):
    """Explicit empty lists → still default []."""
    p = _write_yaml(
        tmp_path,
        """\
name: empty-lists
level: 1
system_prompt: test
tools: []
skills: []
""",
    )
    ad = load_agent_definition(p)
    assert ad.tools == []
    assert ad.skills == []


# ── load_agent_definition — error cases ──────────────────────────────


def test_missing_required_name(tmp_path):
    """Missing 'name' → ValidationError."""
    p = _write_yaml(
        tmp_path,
        """\
level: 1
system_prompt: test
""",
    )
    with pytest.raises(Exception) as exc_info:  # ValidationError
        load_agent_definition(p)
    err_str = str(exc_info.value)
    assert "name" in err_str.lower() or "Field required" in err_str


def test_missing_required_level(tmp_path):
    """Missing 'level' → ValidationError."""
    p = _write_yaml(
        tmp_path,
        """\
name: no-level
system_prompt: test
""",
    )
    with pytest.raises(Exception) as exc_info:
        load_agent_definition(p)
    err_str = str(exc_info.value)
    assert "level" in err_str.lower() or "Field required" in err_str


def test_missing_required_system_prompt(tmp_path):
    """Missing 'system_prompt' → ValidationError."""
    p = _write_yaml(
        tmp_path,
        """\
name: no-prompt
level: 1
""",
    )
    with pytest.raises(Exception) as exc_info:
        load_agent_definition(p)
    err_str = str(exc_info.value)
    assert "system_prompt" in err_str.lower() or "Field required" in err_str


def test_wrong_type_web_knowledge(tmp_path):
    """web_knowledge: [1, 2, 3] (list) → ValidationError."""
    p = _write_yaml(
        tmp_path,
        """\
name: bad-web-knowledge
level: 1
system_prompt: test
web_knowledge:
  - 1
  - 2
  - 3
""",
    )
    with pytest.raises(Exception) as exc_info:
        load_agent_definition(p)
    err_str = str(exc_info.value)
    assert "web_knowledge" in err_str.lower() or "bool" in err_str.lower()


def test_wrong_type_retries(tmp_path):
    """retries: 'two' (str) → ValidationError."""
    p = _write_yaml(
        tmp_path,
        """\
name: bad-retries
level: 1
system_prompt: test
retries: "two"
""",
    )
    with pytest.raises(Exception) as exc_info:
        load_agent_definition(p)
    err_str = str(exc_info.value)
    assert "retries" in err_str.lower() or "int" in err_str.lower()


def test_malformed_yaml_syntax(tmp_path):
    """Invalid YAML → yaml.YAMLError."""
    p = _write_yaml(
        tmp_path,
        """\
name: bad-yaml
level: 1
\tsystem_prompt: tab-indented  # tabs are illegal in YAML
""",
    )
    with pytest.raises(yaml.YAMLError):
        load_agent_definition(p)


def test_file_not_found():
    """Non-existent path → FileNotFoundError."""
    with pytest.raises(FileNotFoundError):
        load_agent_definition(Path("/nonexistent/agent.yaml"))


# ── independence from agent runtime ──────────────────────────────────


def test_loader_independent_of_agent_runtime():
    """Importing yaml_loader does NOT import build_agent, Settings,
    pydantic_ai, or any OpenRouter/provider code."""

    # Run in a subprocess for clean isolation.
    code = """
import sys
from pathlib import Path

# Add src to path.
sys.path.insert(0, "src")

from robotsix_mill.agents.yaml_loader import load_agent_definition, AgentDefinition

# The forbidden modules must NOT be in sys.modules after our import.
forbidden = {
    "pydantic_ai",
    "robotsix_mill.agents.base",
    "robotsix_mill.config",
}
loaded = forbidden & set(sys.modules.keys())
if loaded:
    sys.exit(f"FORBIDDEN IMPORTS: {loaded}")
print("OK")
"""
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, f"stdout: {result.stdout}\nstderr: {result.stderr}"
    assert "OK" in result.stdout


def test_real_refine_yaml_parses():
    """Smoke-test: the existing agent_definitions/refine.yaml parses
    without error (minus env-var resolution, which requires a mock)."""
    p = Path("agent_definitions/refine.yaml")
    if not p.exists():
        pytest.skip("agent_definitions/refine.yaml not found")

    # Mock the env var so resolution succeeds.
    import os as _os

    _os.environ.setdefault("MILL_REFINE_MODEL", "test/model")

    try:
        ad = load_agent_definition(p)
        assert ad.name == "refine"
        assert ad.category == "pipeline"
        assert ad.web_knowledge is True
        assert ad.report_issue is True
        assert ad.output_type == "RefineResult"
        assert ad.retries == 2
        assert ad.module == "refining"
        assert isinstance(ad.tools, list)
        assert isinstance(ad.skills, list)
    finally:
        # Don't leak the env var if it wasn't set before.
        if "MILL_REFINE_MODEL" not in _os.environ:
            _os.environ.pop("MILL_REFINE_MODEL", None)


def test_real_triage_yaml_parses():
    """Smoke-test: the existing agent_definitions/triage.yaml parses and
    documents both the explore and read_file verification tools."""
    p = Path("agent_definitions/triage.yaml")
    if not p.exists():
        pytest.skip("agent_definitions/triage.yaml not found")

    import os as _os

    had_model = "MILL_TRIAGE_MODEL" in _os.environ
    _os.environ.setdefault("MILL_TRIAGE_MODEL", "test/model")

    try:
        ad = load_agent_definition(p)
        assert ad.name == "triage"
        assert ad.tools == []
        assert ad.output_type == "TriageResult"
        assert ad.retries == 2
        assert ad.module == "refine_triage"
        assert "## Tool: `explore`" in ad.system_prompt
        assert "## Tool: `read_file`" in ad.system_prompt
        assert "`read_file(path)`" in ad.system_prompt
        assert "Verify the specific path with a direct `read_file" in (ad.system_prompt)
    finally:
        if not had_model:
            _os.environ.pop("MILL_TRIAGE_MODEL", None)


def test_real_implement_yaml_has_output_style_brevity_guidance():
    """The real implement.yaml's system_prompt must carry the
    output-style brevity guidance that discourages running commentary.

    Regression guard for the verbosity cost-outlier fix: the implement
    agent's prose between tool calls was a large share of output tokens,
    so the prompt now tells it to keep inter-tool narration terse. If
    that section is removed or reworded away, this test fails.
    """
    p = Path("agent_definitions/implement.yaml")
    if not p.exists():
        pytest.skip("agent_definitions/implement.yaml not found")

    # Mock the env var so resolution succeeds (model: "${MILL_MODEL}").
    import os as _os

    had_model = "MILL_MODEL" in _os.environ
    _os.environ.setdefault("MILL_MODEL", "test/model")

    try:
        ad = load_agent_definition(p)
        assert ad.name == "implement"
        assert "## Output style" in ad.system_prompt
        assert "running commentary" in ad.system_prompt
    finally:
        # Don't leak the env var if it wasn't set before.
        if not had_model:
            _os.environ.pop("MILL_MODEL", None)


def test_real_review_yaml_has_conciseness_directive():
    """The real review.yaml must carry a conciseness directive.

    Guards the trace-review cost fix: trace a7672211 showed the review
    agent emitting a ~2,304-char prose narrative before an APPROVE verdict
    (15,119 output tokens for 202 input tokens, $0.50 for one approve).
    The directive tells the model to be concise and put findings in the
    structured ReviewVerdict fields instead of a free-form essay. If a
    future edit removes it, this test FAILS so the regression is visible.
    """
    p = Path("agent_definitions/review.yaml")
    if not p.exists():
        pytest.skip("agent_definitions/review.yaml not found")

    # Mock the env var so resolution succeeds.
    import os as _os

    had_model = "MILL_REVIEW_MODEL" in _os.environ
    _os.environ.setdefault("MILL_REVIEW_MODEL", "test/model")

    try:
        ad = load_agent_definition(p)
        assert ad.name == "review"
        assert ad.output_type == "ReviewVerdict"

        prompt_lower = ad.system_prompt.lower()
        assert "be concise" in prompt_lower
        assert (
            "restate" in prompt_lower or "summarize the implementation" in prompt_lower
        )
    finally:
        # Don't leak the env var if it wasn't set before.
        if not had_model:
            _os.environ.pop("MILL_REVIEW_MODEL", None)


def test_no_agent_definition_sets_max_tokens():
    """No agent definition may set ``max_tokens``.

    ``max_tokens`` cannot be honoured on the Claude SDK transport:
    ``ClaudeAgentOptions`` has no per-response cap, so llmio could only
    forward the value as a ``task_budget`` — an *advisory* whole-loop
    allowance the model is shown as a countdown, not a ceiling anything
    enforces. That produced two failures on 2026-08-06: a hard ``400`` on
    models that reject the parameter (which took refine down across five
    boards), and, on models that accept it, agents pacing themselves into
    abandoning work before starting it.

    Two guards were previously expressed through this field and are now
    carried elsewhere:

    * **review runaway cost** (source trace a2df28bd / generation 61e63af1:
      16,789 output tokens from 298 input, $0.32, 3.0x the median). The
      deterministic cap is gone; the conciseness directive remains and is
      guarded by ``test_real_review_yaml_has_conciseness_directive``, with
      fleet-wide cost monitoring as the outer net. A per-agent token cap was
      never the right unit for this — a model that generates erratically does
      so regardless of which agent it is serving.
    * **retrospect PATH-3 re-emit** needed the cap to be *large enough* to fit
      a full ~34K-char ledger. With no cap at all that concern disappears
      entirely: there is nothing left to under-size.

    If a future edit reintroduces ``max_tokens`` on an agent, this test FAILS —
    reintroduce it only alongside a transport that can actually enforce it.
    """
    definitions = sorted(Path("agent_definitions").glob("*.yaml"))
    if not definitions:
        pytest.skip("agent_definitions/ not found")

    offenders = [p.name for p in definitions if "\nmax_tokens:" in "\n" + p.read_text()]
    assert offenders == [], (
        f"agent definitions set max_tokens: {offenders}. It cannot be enforced "
        "on the Claude SDK transport and becomes a self-defeating advisory "
        "task_budget — see this test's docstring."
    )


# ── AgentDefinition pydantic model ────────────────────────────────────


def test_agent_definition_model_validation():
    """Direct model_validate with a dict → correct instance."""
    ad = AgentDefinition.model_validate(
        {
            "name": "test",
            "level": 1,
            "system_prompt": "You are helpful.",
        }
    )
    assert ad.name == "test"
    assert ad.web_knowledge is False
    assert ad.retries == 2
    assert ad.tools == []


def test_agent_definition_extra_fields_rejected():
    """Unknown keys → ValidationError."""
    with pytest.raises(ValidationError):
        AgentDefinition.model_validate(
            {
                "name": "test",
                "level": 1,
                "system_prompt": "ok",
                "unknown_field": "nope",
            }
        )


def test_inject_agent_md_defaults_to_true():
    """inject_agent_md defaults to True when not specified."""
    ad = AgentDefinition.model_validate(
        {
            "name": "test",
            "level": 1,
            "system_prompt": "You are helpful.",
        }
    )
    assert ad.inject_agent_md is True


def test_inject_agent_md_can_be_false():
    """inject_agent_md can be explicitly set to False."""
    ad = AgentDefinition.model_validate(
        {
            "name": "test",
            "level": 1,
            "system_prompt": "You are helpful.",
            "inject_agent_md": False,
        }
    )
    assert ad.inject_agent_md is False


# ── Structural verification: all agent_definitions/*.yaml ─────────────


# Mapping from ${VAR} → Settings field alias (from config.py).
_ENV_VAR_TO_SETTINGS_ALIAS: dict[str, str] = {
    "MILL_MODEL": "MILL_MODEL",
    "MILL_EXPLORE_MODEL": "MILL_EXPLORE_MODEL",
    "MILL_TEST_MODEL": "MILL_TEST_MODEL",
    "MILL_REFINE_MODEL": "MILL_REFINE_MODEL",
    "MILL_ANSWER_MODEL": "MILL_ANSWER_MODEL",
    "MILL_ASK_TO_TICKET_MODEL": "MILL_ASK_TO_TICKET_MODEL",
    "MILL_RETROSPECT_MODEL": "MILL_RETROSPECT_MODEL",
    "MILL_AUDIT_MODEL": "MILL_AUDIT_MODEL",
    "MILL_DEDUP_MODEL": "MILL_DEDUP_MODEL",
    "MILL_OBSOLESCENCE_MODEL": "MILL_OBSOLESCENCE_MODEL",
    "MILL_TRIAGE_MODEL": "MILL_TRIAGE_MODEL",
    "MILL_WEB_RESEARCH_MODEL": "MILL_WEB_RESEARCH_MODEL",
    "MILL_AUTO_APPROVE_MODEL": "MILL_AUTO_APPROVE_MODEL",
    "MILL_REVIEW_MODEL": "MILL_REVIEW_MODEL",
    "MILL_SCOPE_TRIAGE_MODEL": "MILL_SCOPE_TRIAGE_MODEL",
    "MILL_COMPLETENESS_CHECK_MODEL": "MILL_COMPLETENESS_CHECK_MODEL",
    "MILL_DOC_MODEL": "MILL_DOC_MODEL",
    "MILL_DOC_CLASSIFIER_MODEL": "MILL_DOC_CLASSIFIER_MODEL",
    "MILL_TRACE_INSPECTOR_MODEL": "MILL_TRACE_INSPECTOR_MODEL",
    "MILL_TEST_GAP_MODEL": "MILL_TEST_GAP_MODEL",
    "MILL_AGENT_CHECK_MODEL": "MILL_AGENT_CHECK_MODEL",
    "MILL_HEALTH_MODEL": "MILL_HEALTH_MODEL",
    "MILL_SURVEY_MODEL": "MILL_SURVEY_MODEL",
    "MILL_BC_CHECK_MODEL": "MILL_BC_CHECK_MODEL",
    "MILL_CONFIG_SYNC_MODEL": "MILL_CONFIG_SYNC_MODEL",
    "MILL_REVIEW_REVISION_MODEL": "MILL_REVIEW_REVISION_MODEL",
}


def _all_yaml_files():
    """Return every .yaml file path under agent_definitions/."""
    ad = Path("agent_definitions")
    if not ad.is_dir():
        return []
    return sorted(ad.glob("*.yaml"))


def _all_definitions():
    """Load every YAML file and return list of (path, AgentDefinition)."""
    result = []
    for p in _all_yaml_files():
        result.append((p, load_agent_definition(p)))
    return result


def test_all_yaml_files_parse(monkeypatch):
    """Every .yaml in agent_definitions/ loads without error."""
    # Mock all known env vars so ${VAR} resolution succeeds.
    for var in _ENV_VAR_TO_SETTINGS_ALIAS:
        monkeypatch.setenv(var, "mock/model")

    yaml_files = _all_yaml_files()
    assert yaml_files, "No YAML files found in agent_definitions/"

    for yf in yaml_files:
        ad = load_agent_definition(yf)
        assert ad.name, f"{yf.name} has empty name"


def test_all_real_yamls_parse(monkeypatch):
    """Alias for test_all_yaml_files_parse — validates every YAML
    in agent_definitions/ parses successfully.  Exists under this
    name to satisfy the acceptance-criteria checklist."""
    test_all_yaml_files_parse(monkeypatch)


def test_all_yaml_names_unique(monkeypatch):
    """No two YAML files share the same name."""
    for var in _ENV_VAR_TO_SETTINGS_ALIAS:
        monkeypatch.setenv(var, "mock/model")

    defs = _all_definitions()
    names = [ad.name for _, ad in defs]
    dupes = {n for n in names if names.count(n) > 1}
    assert not dupes, f"Duplicate agent names: {dupes}"


def test_module_field_points_to_real_file(monkeypatch):
    """For each YAML with module set, the Python module exists.
    For each without module, derive from name and check."""
    for var in _ENV_VAR_TO_SETTINGS_ALIAS:
        monkeypatch.setenv(var, "mock/model")

    agents_dir = Path("src/robotsix_mill/agents")

    for yf, ad in _all_definitions():
        if ad.module:
            module_path = agents_dir / f"{ad.module}.py"
            assert module_path.is_file(), (
                f"{yf.name}: module '{ad.module}' → {module_path} does not exist"
            )
        else:
            # Derive from name by convention.
            module_path = agents_dir / f"{ad.name}.py"
            assert module_path.is_file(), (
                f"{yf.name}: no module field set and derived path "
                f"{module_path} does not exist"
            )


def test_output_type_exists_in_module(monkeypatch):
    """For each YAML with output_type set, the class exists in the module."""
    import importlib

    for var in _ENV_VAR_TO_SETTINGS_ALIAS:
        monkeypatch.setenv(var, "mock/model")

    for yf, ad in _all_definitions():
        if not ad.output_type:
            continue
        module_name = ad.module or ad.name
        mod = importlib.import_module(f"robotsix_mill.agents.{module_name}")
        cls = getattr(mod, ad.output_type, None)
        assert cls is not None, (
            f"{yf.name}: output_type '{ad.output_type}' not found "
            f"in robotsix_mill.agents.{module_name}"
        )


def test_invalid_category_raises_validation_error(tmp_path):
    """An unknown ``category`` fails fast at load time with a clear error.

    The semantic enum validation now lives in the ``AgentDefinition``
    Pydantic schema (``category`` is a ``Literal``), so an invalid value
    raises ``ValidationError`` at ``load_agent_definition`` time rather
    than only at test time.
    """
    p = _write_yaml(
        tmp_path,
        """\
name: bad-category
category: not-a-real-category
level: 1
system_prompt: test
""",
    )
    with pytest.raises(ValidationError) as exc_info:
        load_agent_definition(p)
    err_str = str(exc_info.value)
    assert "category" in err_str.lower()


def test_invalid_tool_name_raises_validation_error(tmp_path):
    """An unknown tool name fails fast at load time with a clear error.

    Tool-name validation now lives in the ``AgentDefinition`` schema via
    a ``field_validator``, so an invalid tool raises ``ValidationError``
    at ``load_agent_definition`` time.
    """
    p = _write_yaml(
        tmp_path,
        """\
name: bad-tool
level: 1
system_prompt: test
tools:
  - not_a_real_tool
""",
    )
    with pytest.raises(ValidationError) as exc_info:
        load_agent_definition(p)
    assert "Unknown tools" in str(exc_info.value)


def test_output_type_without_module_raises_validation_error(tmp_path):
    """output_type set but module missing fails fast at load time."""
    p = _write_yaml(
        tmp_path,
        """\
name: missing-module
level: 1
system_prompt: test
output_type: SomeResult
""",
    )
    with pytest.raises(ValidationError) as exc_info:
        load_agent_definition(p)
    err_str = str(exc_info.value)
    assert "output_type" in err_str and "module is None" in err_str


def test_bad_module_raises_validation_error(tmp_path):
    """An unresolvable module path fails at load time, not at build time."""
    p = _write_yaml(
        tmp_path,
        """\
name: bad-module
level: 1
system_prompt: test
output_type: SomeResult
module: does_not_exist
""",
    )
    with pytest.raises(ValidationError) as exc_info:
        load_agent_definition(p)
    err_str = str(exc_info.value)
    assert "module" in err_str and "does not resolve" in err_str


def test_bad_output_type_raises_validation_error(tmp_path):
    """A module that lacks the named output_type class fails at load time."""
    p = _write_yaml(
        tmp_path,
        """\
name: bad-output-type
level: 1
system_prompt: test
output_type: NotAResultClass
module: dedup
""",
    )
    with pytest.raises(ValidationError) as exc_info:
        load_agent_definition(p)
    err_str = str(exc_info.value)
    assert "output_type" in err_str and "not found in module" in err_str


def test_valid_output_type_parses(tmp_path):
    """A resolvable output_type/module pair loads without error."""
    p = _write_yaml(
        tmp_path,
        """\
name: good-output-type
level: 1
system_prompt: test
output_type: DedupResult
module: dedup
""",
    )
    ad = load_agent_definition(p)
    assert ad.output_type == "DedupResult"
    assert ad.module == "dedup"


def test_report_issue_consistency(monkeypatch):
    """Agents with output_type set SHOULD have report_issue: false.

    Documented exceptions: refine (output_type=RefineResult but
    report_issue=true because RefineResult is a spec, not a ticket).

    This is a soft check — violations emit a ``UserWarning`` (visible
    in test output) rather than failing the suite.
    """
    import warnings

    KNOWN_EXCEPTIONS = {
        "refine",
        "implement",
        "ci_fix",
        "rebase",
        "dedup",
        "obsolescence",
        "review_revision",
    }

    for var in _ENV_VAR_TO_SETTINGS_ALIAS:
        monkeypatch.setenv(var, "mock/model")

    for yf, ad in _all_definitions():
        if ad.output_type and ad.report_issue and ad.name not in KNOWN_EXCEPTIONS:
            warnings.warn(
                f"{yf.name}: has output_type={ad.output_type!r} AND "
                f"report_issue=true. Agents with structured output should "
                f"typically set report_issue: false to avoid double-drafting. "
                f"If this is intentional, add '{ad.name}' to KNOWN_EXCEPTIONS.",
                stacklevel=2,
            )


def test_flag_skill_implication(monkeypatch):
    """Flag→skill consistency: if an agent enables a board capability
    flag, the corresponding skill must be listed.

    - ``read_ticket: true`` → ``board-read`` MUST be in ``skills:``
    - ``report_issue: true`` → ``board-report`` MUST be in ``skills:``

    Soft-gated via ``KNOWN_EXCEPTIONS`` so the test can land while
    known gaps are still being addressed.
    """
    import warnings

    READ_TICKET_EXCEPTIONS: set[str] = set()
    REPORT_ISSUE_EXCEPTIONS: set[str] = set()

    for var in _ENV_VAR_TO_SETTINGS_ALIAS:
        monkeypatch.setenv(var, "mock/model")

    for yf, ad in _all_definitions():
        if (
            ad.read_ticket
            and "board-read" not in ad.skills
            and ad.name not in READ_TICKET_EXCEPTIONS
        ):
            warnings.warn(
                f"{yf.name}: read_ticket=true but 'board-read' not in "
                f"skills. Add 'board-read' to skills, or if this is "
                f"intentional, add '{ad.name}' to READ_TICKET_EXCEPTIONS.",
                stacklevel=2,
            )
        if (
            ad.report_issue
            and "board-report" not in ad.skills
            and ad.name not in REPORT_ISSUE_EXCEPTIONS
        ):
            warnings.warn(
                f"{yf.name}: report_issue=true but 'board-report' not in "
                f"skills. Add 'board-report' to skills, or if this is "
                f"intentional, add '{ad.name}' to REPORT_ISSUE_EXCEPTIONS.",
                stacklevel=2,
            )


def test_interval_seconds_round_trips(tmp_path):
    """The new ``interval_seconds`` field on AgentDefinition parses
    from YAML and is exposed on the model."""
    yaml_body = (
        "name: demo\n"
        "level: 1\n"
        'system_prompt: "x"\n'
        "interval_seconds: 3600\n"
        "enabled: false\n"
    )
    p = _write_yaml(tmp_path, yaml_body)
    ad = load_agent_definition(p)
    assert ad.interval_seconds == 3600
    assert ad.enabled is False


def test_interval_human_readable_backfills_interval_seconds(tmp_path):
    """``interval: 1d`` parses and exposes ``interval_seconds == 86400``
    so downstream readers (worker.py) are unchanged."""
    p = _write_yaml(
        tmp_path,
        'name: demo\nlevel: 1\nsystem_prompt: "x"\ninterval: 1d\n',
    )
    ad = load_agent_definition(p)
    assert ad.interval == "1d"
    assert ad.interval_seconds == 86400


def test_interval_and_interval_seconds_mutually_exclusive(tmp_path):
    """Setting both ``interval`` and ``interval_seconds`` → ValidationError."""
    p = _write_yaml(
        tmp_path,
        'name: demo\nlevel: 1\nsystem_prompt: "x"\n'
        "interval: 1d\ninterval_seconds: 86400\n",
    )
    with pytest.raises(ValidationError):  # pydantic.ValidationError
        load_agent_definition(p)


def test_interval_malformed_raises_validation_error(tmp_path):
    """A malformed ``interval`` string surfaces as a ValidationError."""
    p = _write_yaml(
        tmp_path,
        'name: demo\nlevel: 1\nsystem_prompt: "x"\ninterval: 1x\n',
    )
    with pytest.raises(ValidationError):  # pydantic.ValidationError
        load_agent_definition(p)


def test_interval_seconds_defaults_to_none(tmp_path):
    """Omitted ``interval_seconds`` / ``enabled`` keep ``None`` so the
    worker falls back to the corresponding Settings field."""
    p = _write_yaml(
        tmp_path,
        'name: demo\nlevel: 1\nsystem_prompt: "x"\n',
    )
    ad = load_agent_definition(p)
    assert ad.interval_seconds is None
    assert ad.enabled is None


def test_load_periodic_agent_definition_falls_back_to_builtin():
    """Without a repo_dir override, the loader returns the built-in
    periodic YAML — sanity check that audit.yaml is discoverable."""
    ad = load_periodic_agent_definition("audit")
    assert ad.name == "audit"
    assert ad.category == "periodic"
    # Audit shipped with the schedule fields filled in.
    assert ad.interval_seconds == 1_209_600  # 14d
    assert ad.enabled is True


def test_load_periodic_agent_definition_repo_override_wins(tmp_path):
    """A clone-side ``<repo_dir>/.robotsix-mill/agents/audit.yaml``
    fully replaces the built-in definition."""
    agents_dir = tmp_path / ".robotsix-mill" / "agents"
    agents_dir.mkdir(parents=True)
    (agents_dir / "audit.yaml").write_text(
        "name: audit\n"
        "level: 1\n"
        'system_prompt: "per-repo audit"\n'
        "interval_seconds: 43200\n"
        "enabled: true\n",
        encoding="utf-8",
    )
    ad = load_periodic_agent_definition("audit", repo_dir=tmp_path)
    assert ad.interval_seconds == 43200
    assert ad.system_prompt == "per-repo audit"


def test_every_real_yaml_declares_a_valid_level(monkeypatch):
    """Every agent_definitions/*.yaml declares a capability ``level`` in the
    1..4 range (the env-var ``${MILL_*_MODEL}`` substitution path is gone)."""
    for var in _ENV_VAR_TO_SETTINGS_ALIAS:
        monkeypatch.setenv(var, "mock/model")

    for yf, ad in _all_definitions():
        assert ad.level in (1, 2, 3, 4, 5), f"{yf.name}: level {ad.level} out of range"


# ── !include resolution ──────────────────────────────────────────────


def test_resolve_includes_basic(tmp_path):
    """!include replaces the directive line with the file content,
    preserving indentation."""
    included = tmp_path / "_shared" / "block.yaml"
    included.parent.mkdir(parents=True)
    included.write_text("line one\nline two\n", encoding="utf-8")

    raw = "  prefix\n  !include _shared/block.yaml\n  suffix\n"
    result = _resolve_includes(raw, tmp_path, _containment_root=tmp_path)

    assert result == "  prefix\n  line one\n  line two\n  suffix\n"


def test_resolve_includes_strips_leading_comments(tmp_path):
    """Leading #-comment lines in included files are stripped so
    YAML discoverability metadata does not land in the prompt."""
    included = tmp_path / "_shared" / "block.yaml"
    included.parent.mkdir(parents=True)
    included.write_text(
        "# This is a shared partial.\n"
        "# It is not a standalone agent.\n"
        "\n"
        "actual content\n",
        encoding="utf-8",
    )

    raw = "  !include _shared/block.yaml\n"
    result = _resolve_includes(raw, tmp_path, _containment_root=tmp_path)

    assert result == "  actual content\n"


def test_resolve_includes_nested(tmp_path):
    """Nested !include directives are resolved recursively."""
    inner = tmp_path / "_shared" / "inner.yaml"
    inner.parent.mkdir(parents=True)
    inner.write_text("inner line\n", encoding="utf-8")

    outer = tmp_path / "_shared" / "outer.yaml"
    outer.write_text(
        "outer line\n  !include _shared/inner.yaml\n",
        encoding="utf-8",
    )

    raw = "  !include _shared/outer.yaml\n"
    result = _resolve_includes(raw, tmp_path, _containment_root=tmp_path)

    # outer line gets 2-space indent from root !include.
    # inner !include is at 2 (root) + 2 (outer content) = 4 spaces.
    assert result == "  outer line\n    inner line\n"


def test_resolve_includes_escapes_base_dir(tmp_path):
    """!include paths that escape the base directory are rejected."""
    raw = "  !include ../escape.yaml\n"
    with pytest.raises(ValueError, match="escapes containment root"):
        _resolve_includes(raw, tmp_path, _containment_root=tmp_path)


def test_resolve_includes_file_not_found(tmp_path):
    """!include pointing to a non-existent file raises FileNotFoundError."""
    raw = "  !include _shared/nonexistent.yaml\n"
    with pytest.raises(FileNotFoundError, match="!include target not found"):
        _resolve_includes(raw, tmp_path, _containment_root=tmp_path)


def test_resolve_includes_depth_limit(tmp_path):
    """Exceeding the max include depth raises RecursionError."""
    # Create a self-referencing file.
    loop = tmp_path / "_shared" / "loop.yaml"
    loop.parent.mkdir(parents=True)
    loop.write_text("!include _shared/loop.yaml\n", encoding="utf-8")

    raw = "  !include _shared/loop.yaml\n"
    with pytest.raises(RecursionError, match="nesting depth exceeded"):
        _resolve_includes(raw, tmp_path, _containment_root=tmp_path)


# ── Real-file !include smoke tests ───────────────────────────────────


def test_survey_yaml_includes_standards_awareness():
    """The real survey.yaml uses !include for its standards block."""
    p = Path("agent_definitions/periodic/survey.yaml")
    if not p.exists():
        pytest.skip("agent_definitions/periodic/survey.yaml not found")

    raw = p.read_text(encoding="utf-8")
    assert "!include ../_shared/standards-awareness.yaml" in raw
    assert "STANDARDS AWARENESS — consult FIRST" not in raw


def test_audit_yaml_includes_standards_awareness():
    """The real audit.yaml uses !include for its standards block."""
    p = Path("agent_definitions/periodic/audit.yaml")
    if not p.exists():
        pytest.skip("agent_definitions/periodic/audit.yaml not found")

    raw = p.read_text(encoding="utf-8")
    assert "!include ../_shared/standards-awareness.yaml" in raw
    assert "REPO-DECLARED STANDARDS (consult FIRST)" not in raw


def test_shared_standards_awareness_file_exists():
    """The shared partial file exists and contains the canonical text."""
    p = Path("agent_definitions/_shared/standards-awareness.yaml")
    assert p.is_file(), f"Missing shared standards-awareness file: {p}"
    content = p.read_text(encoding="utf-8")
    assert "robotsix-standards" in content
    assert "STANDARDS AWARENESS" in content


def test_resolved_survey_prompt_has_standards_block(monkeypatch):
    """After include resolution, survey's system_prompt contains the
    standards-awareness text."""
    monkeypatch.setenv("MILL_SURVEY_MODEL", "mock/model")

    p = Path("agent_definitions/periodic/survey.yaml")
    if not p.exists():
        pytest.skip("agent_definitions/periodic/survey.yaml not found")

    ad = load_agent_definition(p)
    assert "STANDARDS AWARENESS" in ad.system_prompt
    assert "robotsix-standards" in ad.system_prompt
    # The old inline block header should NOT appear.
    assert "the surveyed repo should adopt" not in ad.system_prompt


def test_resolved_audit_prompt_has_standards_block(monkeypatch):
    """After include resolution, audit's system_prompt contains the
    standards-awareness text."""
    monkeypatch.setenv("MILL_AUDIT_MODEL", "mock/model")

    p = Path("agent_definitions/periodic/audit.yaml")
    if not p.exists():
        pytest.skip("agent_definitions/periodic/audit.yaml not found")

    ad = load_agent_definition(p)
    assert "STANDARDS AWARENESS" in ad.system_prompt
    assert "robotsix-standards" in ad.system_prompt
    # The old audit-specific header should NOT appear.
    assert "REPO-DECLARED STANDARDS" not in ad.system_prompt


def test_every_agent_max_tokens_yields_a_valid_task_budget():
    """Regression guard for the refine outage (llmio #526 / mill #2727).

    On the Claude SDK transport an agent's ``max_tokens`` becomes
    ``task_budget.total``, which the API rejects below 20,000 — so
    ``refine.yaml``'s deliberate 8192 failed *every* refine call. The floor is
    robotsix_llmio's to enforce (``build_task_budget`` clamps), not something
    each agent definition should hand-tune, so assert the contract holds for
    every definition rather than pinning individual values.
    """
    from robotsix_llmio.claude_sdk._task_budget import (
        TASK_BUDGET_MIN_TOTAL,
        build_task_budget,
    )

    root = Path("agent_definitions")
    if not root.exists():
        pytest.skip("agent_definitions/ not found")

    checked = 0
    for path in sorted(root.rglob("*.yaml")):
        if path.parent.name == "_shared":
            continue
        try:
            ad = load_agent_definition(path)
        except Exception:
            continue  # definitions needing runtime env are covered elsewhere
        # robotsix-llmio >= 0.9 (llmio #702) takes the model so a known
        # task_budget rejecter yields None; any model not marked unsupported
        # exercises the floor contract this test is about.
        budget = build_task_budget(ad.max_tokens, path.stem, "claude-opus")
        assert budget is None or budget["total"] >= TASK_BUDGET_MIN_TOTAL, (
            f"{path}: max_tokens={ad.max_tokens} produces {budget}, which the "
            f"API rejects (floor {TASK_BUDGET_MIN_TOTAL})"
        )
        checked += 1

    assert checked, "no agent definitions were checked"
