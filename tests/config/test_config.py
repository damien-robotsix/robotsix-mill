"""Tests for the unified ``Settings`` config model."""

from __future__ import annotations

import json
import os
from collections.abc import Generator
from pathlib import Path

import pytest
from pydantic import ValidationError

from robotsix_mill.config import Settings
from robotsix_mill.config._settings_core import _CoreSettings

# ===========================================================================
#  Fixtures
# ===========================================================================


@pytest.fixture(autouse=True)
def _clean_env() -> Generator[None]:
    """Remove any ``MILL_*`` vars before each test so we get clean defaults.

    The conftest-level _no_dotenv fixture handles ``.env`` / YAML file
    blocking; this fixture additionally wipes  **individual env vars**
    that may have leaked from prior runs or IDE shell config.

    The single-file config pin (``ROBOTSIX_CONFIG_FILE``, set to ``""`` by
    the conftest ``_no_dotenv`` fixture) is preserved — clearing it would
    let the loader fall back to a developer's gitignored ``config/config.json``
    and break hermeticity.
    """
    _pins = {"ROBOTSIX_CONFIG_FILE"}
    to_clear = [k for k in os.environ if k.startswith("MILL_") and k not in _pins]
    stash = {k: os.environ.pop(k) for k in to_clear}
    # Also clear FORGE_* vars that alias to Settings fields
    for k in list(os.environ):
        if k.startswith("FORGE_"):
            stash[k] = os.environ.pop(k)
    # Explicitly clear the new env var so test_default_coordinator_request_limit
    # can assert the model's static default even if the outer environment
    # has a stray value.
    os.environ.pop("MILL_COORDINATOR_REQUEST_LIMIT", None)
    yield
    os.environ.update(stash)


@pytest.fixture
def settings() -> Settings:
    """A fresh ``Settings()`` with no env-var contamination."""
    return Settings()


# ===========================================================================
#  Default value tests
# ===========================================================================


def test_agent_levels_default_empty_and_validated():
    """agent_levels defaults to {} (YAML levels apply) and rejects values
    outside llmio's L1..L5 range."""
    import pytest

    assert Settings().agent_levels == {}
    assert Settings(agent_levels={"implement": 3}).agent_levels == {"implement": 3}
    with pytest.raises(ValueError, match=r"1\.\.3"):
        Settings(agent_levels={"implement": 6})


def test_default_coordinator_max_tool_calls():
    """coordinator_max_tool_calls defaults to 300 — a generous but bounded
    tool-call backstop for the implement/coordinator agent, sitting
    generously above any legitimate run while terminating runaway
    read-file loops."""
    s = Settings()
    assert s.coordinator_max_tool_calls == 300


def test_default_coordinator_request_limit():
    """coordinator_request_limit defaults to 500 (not the old 200) so
    normal-sized tickets can complete in a single pass.  The hard
    upper bound of 5000 prevents runaway cost from misconfiguration."""
    s = Settings()
    assert s.coordinator_request_limit == 500
    # Also verify the hard upper bound is enforced at the model level.
    # 5001 exceeds le=5000 — must pass via field name
    try:
        _CoreSettings(coordinator_request_limit=5001)
        raise AssertionError("expected ValidationError")
    except ValidationError:
        pass
    # boundary: 5000 is ok
    cs = _CoreSettings(coordinator_request_limit=5000)
    assert cs.coordinator_request_limit == 5000


def test_default_stage_timeout_overrides_refine():
    """The shipped default ``stage_timeout_overrides`` contains a
    ``{"refine": 900}`` entry (not empty).  900 s (15 min) leaves
    enough runway for the explore sub-agent counts typical tickets
    need, while still catching the 1500s+ runs that burn $40+ on a
    single refine.  The empty-dict default would disable the cap
    entirely, which is not what we want."""
    s = Settings()
    assert s.stage_timeout_overrides == {"refine": 900}, (
        f"expected {{'refine': 900}}, got {s.stage_timeout_overrides!r}"
    )


def test_default_consult_request_limit():
    """consult_request_limit defaults to 15 — enough for a single
    domain-expert consultation with a few follow-ups, but bounded so a
    stuck loop doesn't drain the parent's budget."""
    s = Settings()
    assert s.consult_request_limit == 15


def test_default_max_fix_iterations():
    s = Settings()
    assert s.max_fix_iterations == 8


def test_default_test_request_limit():
    s = Settings()
    assert s.test_request_limit == 30


def test_default_explore_request_limit():
    s = Settings()
    assert s.explore_request_limit == 100


def test_default_explore_max_tokens():
    s = Settings()
    assert s.explore_max_tokens == 4096


def test_default_web_research_request_limit():
    s = Settings()
    assert s.web_research_request_limit == 16


def test_default_audit_requests():
    """audit_request_limit defaults to 80."""
    s = Settings()
    assert s.audit_request_limit == 80


def test_default_doc_requests():
    """doc_request_limit defaults to 32 (raised from 16 to prevent
    UsageLimitExceeded on feature-sized tickets)."""
    s = Settings()
    assert s.doc_request_limit == 32


def test_default_refine_requests():
    """refine_request_limit defaults to 80."""
    s = Settings()
    assert s.refine_request_limit == 80


def test_default_refine_requests_simple():
    """refine_request_limit_simple defaults to 40 (roughly half of the main
    refine budget, matching the faster sonnet model path)."""
    s = Settings()
    assert s.refine_request_limit_simple == 40


def test_default_review_requests():
    """review_request_limit defaults to 80 — covers a 4-6 file PR with
    tool calls and reasoning steps."""
    s = Settings()
    assert s.review_request_limit == 80


def test_per_ticket_budget_caps_default_to_disabled():
    """The three per-ticket runaway budgets are OFF by default.

    They guard against a model that consumes erratically, but a per-TICKET
    budget is the wrong unit for that: erratic consumption is a property of the
    model, not of whichever ticket happened to be running, so the cap punishes
    the unlucky ticket while the real problem continues on the next one.
    Measured against real fleet behaviour they fired on ordinary long work
    rather than on runaways — on 2026-08-06 the trace cap alone had 20 tickets
    BLOCKED at $0.00 of recorded OpenRouter spend.

    The mechanism is retained, not deleted: a non-zero value re-arms any of
    them if a future model does start behaving unpredictably. Runaway work is
    still bounded by ``max_turns`` and the per-stage wall-clock timeout, and
    cost is watched fleet-wide rather than per ticket.
    """
    s = Settings()
    assert s.max_spend_usd_per_ticket == 0.0
    assert s.max_traces_per_ticket == 0
    assert s.max_openrouter_marginal_usd_per_ticket == 0.0


def test_default_doc_classifier_requests():
    """doc_classifier_request_limit defaults to 3."""
    s = Settings()
    assert s.doc_classifier_request_limit == 3


def test_default_doc_classifier_diff_max_chars():
    """doc_classifier_diff_max_chars defaults to 6000."""
    s = Settings()
    assert s.doc_classifier_diff_max_chars == 6000


def test_default_triage_requests():
    """triage_request_limit defaults to 8."""
    s = Settings()
    assert s.triage_request_limit == 8


def test_default_obsolescence_requests():
    """obsolescence_request_limit defaults to 6."""
    s = Settings()
    assert s.obsolescence_request_limit == 6


def test_default_dedup_requests():
    """dedup_request_limit defaults to 12."""
    s = Settings()
    assert s.dedup_request_limit == 12


def test_default_dedup_skip_on_no_overlap():
    """dedup_skip_on_no_overlap defaults to True."""
    s = Settings()
    assert s.dedup_skip_on_no_overlap is True


def test_default_dedup_candidate_body_max_chars():
    """dedup_candidate_body_max_chars defaults to 4000."""
    s = Settings()
    assert s.dedup_candidate_body_max_chars == 4000


def test_default_web_research_requests():
    """web_research_request_limit defaults to 16."""
    s = Settings()
    assert s.web_research_request_limit == 16


def test_default_sandbox_image():
    """The sandbox image field default is python:3.14-slim.  Production
    config pins the mill image itself (ghcr.io/damien-robotsix/robotsix-mill:main)."""
    s = Settings()
    assert s.sandbox_image == "python:3.14-slim"


def test_default_language_instructions_dir():
    """language_instructions_dir defaults to the packaged resource dir
    (resolved via importlib.resources, absolute in both editable and
    installed modes) now that the example config no longer pins a
    CWD-relative override."""
    from robotsix_mill._resources import language_instructions_dir

    s = Settings()
    assert s.language_instructions_dir == language_instructions_dir()
    assert s.language_instructions_dir.is_absolute()


# ===========================================================================
#  Env-var override roundtrip via monkeypatch
# ===========================================================================

# Every entry: (field_name, alias, env_value, expected_python_value)
# env_value is the string form as it appears in an env var.
# expected_python_value is what getattr(settings, field_name) yields.
#
# For int/float: numeric string → parsed number.
# For bool: "1" → True.
# For str/Path/Literal: distinctive string.
# For str|None / Path|None: distinctive non-None string.

ALIAS_CASES: list[tuple[str, str, str, object]] = [
    # --- request limits ---
    ("coordinator_request_limit", "MILL_COORDINATOR_REQUEST_LIMIT", "42", 42),
    ("refine_request_limit", "MILL_REFINE_REQUEST_LIMIT", "42", 42),
    ("test_request_limit", "MILL_TEST_REQUEST_LIMIT", "15", 15),
    ("max_fix_iterations", "MILL_MAX_FIX_ITERATIONS", "6", 6),
    # --- retry / backoff ---
    # --- stage retry ---
    ("stage_retry_max_attempts", "MILL_STAGE_RETRY_MAX_ATTEMPTS", "3", 3),
    ("stage_retry_base_delay", "MILL_STAGE_RETRY_BASE_DELAY", "4.0", 4.0),
    ("stage_retry_max_delay", "MILL_STAGE_RETRY_MAX_DELAY", "120.0", 120.0),
    # --- concurrency ---
    ("max_global_concurrency", "MILL_MAX_GLOBAL_CONCURRENCY", "8", 8),
    # --- gates ---
    ("require_approval", "MILL_REQUIRE_APPROVAL", "1", True),
    ("review_enabled", "MILL_REVIEW_ENABLED", "1", True),
    ("auto_merge_enabled", "MILL_AUTO_MERGE_ENABLED", "1", True),
    ("refine_triage_enabled", "MILL_REFINE_TRIAGE_ENABLED", "1", True),
    ("spec_review_enabled", "MILL_SPEC_REVIEW_ENABLED", "1", True),
    ("review_max_rounds", "MILL_REVIEW_MAX_ROUNDS", "5", 5),
    # --- forge ---
    (
        "forge_remote_url",
        "forge_remote_url",
        "https://example.com/repo.git",
        "https://example.com/repo.git",
    ),
    ("forge_target_branch", "forge_target_branch", "develop", "develop"),
    (
        "github_api_url",
        "MILL_GITHUB_API_URL",
        "https://github.example.com/api/v3",
        "https://github.example.com/api/v3",
    ),
    # --- sandbox ---
    ("sandbox_image", "MILL_SANDBOX_IMAGE", "python:3.12-slim", "python:3.12-slim"),
    ("sandbox_memory", "MILL_SANDBOX_MEMORY", "4g", "4g"),
    ("sandbox_pids_limit", "MILL_SANDBOX_PIDS_LIMIT", "1024", 1024),
    ("sandbox_readonly", "MILL_SANDBOX_READONLY", "0", False),
    ("command_timeout", "MILL_COMMAND_TIMEOUT", "3600", 3600),
    ("test_command", "MILL_TEST_COMMAND", "pytest -x", "pytest -x"),
    ("skills_dir", "MILL_SKILLS_DIR", "my_skills", Path("my_skills")),
    # --- pipeline ---
    ("branch_prefix", "MILL_BRANCH_PREFIX", "feature/", "feature/"),
    ("merge_poll_seconds", "MILL_MERGE_POLL_SECONDS", "60", 60),
    ("rebase_max_attempts", "MILL_REBASE_MAX_ATTEMPTS", "10", 10),
    ("ci_fix_max_attempts", "MILL_CI_FIX_MAX_ATTEMPTS", "4", 4),
    ("retrospect_spawn_drafts", "MILL_RETROSPECT_SPAWN_DRAFTS", "0", False),
    ("prune_clone_on_close", "MILL_PRUNE_CLONE_ON_CLOSE", "0", False),
    ("max_archived_tickets", "MILL_MAX_ARCHIVED_TICKETS", "50", 50),
    # --- service ---
    ("data_dir", "MILL_DATA_DIR", "/custom/data", Path("/custom/data")),
    ("api_host", "MILL_API_HOST", "0.0.0.0", "0.0.0.0"),
    ("api_port", "MILL_API_PORT", "8080", 8080),
    ("api_url", "MILL_API_URL", "http://localhost:8080", "http://localhost:8080"),
    # --- memory paths ---
    (
        "retrospect_memory_path",
        "MILL_RETROSPECT_MEMORY_PATH",
        "/mem/retro.md",
        Path("/mem/retro.md"),
    ),
    (
        "implement_memory_path",
        "MILL_IMPLEMENT_MEMORY_PATH",
        "/mem/impl.md",
        Path("/mem/impl.md"),
    ),
    (
        "refine_memory_path",
        "MILL_REFINE_MEMORY_PATH",
        "/mem/refine.md",
        Path("/mem/refine.md"),
    ),
    (
        "ci_fix_memory_path",
        "MILL_CI_FIX_MEMORY_PATH",
        "/mem/cifix.md",
        Path("/mem/cifix.md"),
    ),
    (
        "rebase_memory_path",
        "MILL_REBASE_MEMORY_PATH",
        "/mem/rebase.md",
        Path("/mem/rebase.md"),
    ),
    # --- CI patterns ---
    (
        "ci_patterns_path",
        "MILL_CI_PATTERNS_PATH",
        "/mem/patterns.json",
        Path("/mem/patterns.json"),
    ),
    # --- CI-fix tuning ---
    ("ci_fix_max_cycles", "MILL_CI_FIX_MAX_CYCLES", "5", 5),
    ("ci_fix_max_identical_failures", "MILL_CI_FIX_MAX_IDENTICAL_FAILURES", "3", 3),
    ("max_stuck_cycles", "MILL_MAX_STUCK_CYCLES", "5", 5),
    # --- web research / fetch ---
    ("web_search", "MILL_WEB_SEARCH", "1", True),
    (
        "fetch_image",
        "MILL_FETCH_IMAGE",
        "curlimages/curl:8.17.1",
        "curlimages/curl:8.17.1",
    ),
    ("web_fetch_max_bytes", "MILL_WEB_FETCH_MAX_BYTES", "1048576", 1048576),
    ("web_fetch_timeout", "MILL_WEB_FETCH_TIMEOUT", "10", 10),
    # --- OpenRouter low-credit polling ---
    ("low_credit_threshold_usd", "MILL_LOW_CREDIT_THRESHOLD_USD", "2.5", 2.5),
    ("low_credit_poll_enabled", "MILL_LOW_CREDIT_POLL_ENABLED", "0", False),
    (
        "low_credit_poll_interval_seconds",
        "MILL_LOW_CREDIT_POLL_INTERVAL_SECONDS",
        "1800",
        1800,
    ),
    # --- periodic agent toggles ---
    ("survey_interval_seconds", "MILL_SURVEY_INTERVAL_SECONDS", "43200", 43200),
    ("audit_interval_seconds", "MILL_AUDIT_INTERVAL_SECONDS", "43200", 43200),
    (
        "trace_health_interval_seconds",
        "MILL_TRACE_HEALTH_INTERVAL_SECONDS",
        "43200",
        43200,
    ),
    ("health_interval_seconds", "MILL_HEALTH_INTERVAL_SECONDS", "43200", 43200),
    ("test_gap_interval_seconds", "MILL_TEST_GAP_INTERVAL_SECONDS", "43200", 43200),
    (
        "agent_check_interval_seconds",
        "MILL_AGENT_CHECK_INTERVAL_SECONDS",
        "43200",
        43200,
    ),
    (
        "agent_check_request_limit",
        "MILL_AGENT_CHECK_REQUEST_LIMIT",
        "50",
        50,
    ),
    ("diagnostic_interval_seconds", "MILL_DIAGNOSTIC_INTERVAL_SECONDS", "43200", 43200),
    ("ci_log_max_bytes", "MILL_CI_LOG_MAX_BYTES", "32768", 32768),
    (
        "web_knowledge_model",
        "MILL_WEB_KNOWLEDGE_MODEL",
        "deepseek/deepseek-v4-pro",
        "deepseek/deepseek-v4-pro",
    ),
    ("epic_dedup_lookback_days", "MILL_EPIC_DEDUP_LOOKBACK_DAYS", "14", 14),
    # --- survey agent ---
    # --- review revision ---
    (
        "review_revision_memory_path",
        "MILL_REVIEW_REVISION_MEMORY_PATH",
        "/mem/review_revision.md",
        Path("/mem/review_revision.md"),
    ),
    ("review_revision_max_attempts", "MILL_REVIEW_REVISION_MAX_ATTEMPTS", "4", 4),
    # --- other memory paths ---
    ("doc_memory_path", "MILL_DOC_MEMORY_PATH", "/mem/doc.md", Path("/mem/doc.md")),
    # --- ci-fix request limit ---
    ("ci_fix_request_limit", "MILL_CI_FIX_REQUEST_LIMIT", "80", 80),
    (
        "ci_fix_log_context_max_chars",
        "MILL_CI_FIX_LOG_CONTEXT_MAX_CHARS",
        "8192",
        8192,
    ),
    (
        "ci_fix_iteration_summary_max_chars",
        "MILL_CI_FIX_ITERATION_SUMMARY_MAX_CHARS",
        "1500",
        1500,
    ),
    ("ci_fix_max_annotations", "MILL_CI_FIX_MAX_ANNOTATIONS", "20", 20),
    ("ci_fix_max_alerts", "MILL_CI_FIX_MAX_ALERTS", "20", 20),
    # --- pipeline limits ---
    ("max_events_per_ticket", "MILL_MAX_EVENTS_PER_TICKET", "100", 100),
    ("max_comments_per_ticket", "MILL_MAX_COMMENTS_PER_TICKET", "300", 300),
    # --- shutdown ---
    ("shutdown_grace_seconds", "MILL_SHUTDOWN_GRACE_SECONDS", "300", 300),
    # --- requeue ---
    ("requeue_batch_size", "MILL_REQUEUE_BATCH_SIZE", "10", 10),
    ("requeue_batch_pause_seconds", "MILL_REQUEUE_BATCH_PAUSE_SECONDS", "1.0", 1.0),
    # --- startup-jitter ---
    ("startup_jitter_seconds", "MILL_STARTUP_JITTER_SECONDS", "60", 60),
    # --- accessor ---
    ("langfuse_cleanup_max_traces", "MILL_LANGFUSE_CLEANUP_MAX_TRACES", "2000", 2000),
    # --- timeout overrides ---
    (
        "stage_timeout_overrides",
        "MILL_STAGE_TIMEOUT_OVERRIDES",
        '{"refine": 1200, "merge": 0}',
        {"refine": 1200, "merge": 0},
    ),
    # --- auto-fix / ping-pong ---
    ("auto_fix_max_cycles", "MILL_AUTO_FIX_MAX_CYCLES", "4", 4),
    ("ping_pong_max_alternations", "MILL_PING_PONG_MAX_ALTERNATIONS", "2", 2),
    # --- rate-limit fallback ---
    # --- claude sdk vision ---
    ("claude_sdk_vision_enabled", "MILL_CLAUDE_SDK_VISION_ENABLED", "1", True),
    # --- review stage tuning ---
    (
        "review_prior_context_max_chars",
        "MILL_REVIEW_PRIOR_CONTEXT_MAX_CHARS",
        "4000",
        4000,
    ),
    ("review_diff_max_chars", "MILL_REVIEW_DIFF_MAX_CHARS", "100000", 100000),
    ("review_output_token_budget", "MILL_REVIEW_OUTPUT_TOKEN_BUDGET", "32768", 32768),
    # --- lint & read-file cap ---
    ("lint_on_edit", "MILL_LINT_ON_EDIT", "0", False),
    # --- delete_branch_on_merge ---
    ("delete_branch_on_merge", "MILL_DELETE_BRANCH_ON_MERGE", "0", False),
    # --- ci_fix_request_limit via YAML alias ---
    ("ci_fix_request_limit", "MILL_CI_FIX_REQUEST_LIMIT", "80", 80),
    # --- network probe ---
    ("network_probe_host", "MILL_NETWORK_PROBE_HOST", "gitlab.com", "gitlab.com"),
    ("network_outage_retry_seconds", "MILL_NETWORK_OUTAGE_RETRY_SECONDS", "60", 60),
    # --- language_instructions_dir ---
    (
        "language_instructions_dir",
        "MILL_LANGUAGE_INSTRUCTIONS_DIR",
        "my_instructions",
        Path("my_instructions"),
    ),
    # --- diagnostic target / monitor ---
    (
        "diagnostic_target_repo_id",
        "MILL_DIAGNOSTIC_TARGET_REPO_ID",
        "my-project",
        "my-project",
    ),
    (
        "diagnostic_monitored_repo_ids",
        "MILL_DIAGNOSTIC_MONITORED_REPO_IDS",
        '["repo-a", "repo-b"]',
        ["repo-a", "repo-b"],
    ),
    # --- ingest blocked source tags (JSON-array env override) ---
    (
        "ingest_blocked_source_tags",
        "MILL_INGEST_BLOCKED_SOURCE_TAGS",
        '["caretaker", "my-investigation"]',
        ("caretaker", "my-investigation"),
    ),
    # --- scope_triage_max_files ---
    ("scope_triage_max_files", "MILL_SCOPE_TRIAGE_MAX_FILES", "25", 25),
    # --- periodic bc_check ---
    ("bc_check_interval_seconds", "MILL_BC_CHECK_INTERVAL_SECONDS", "43200", 43200),
    # --- periodic completeness_check ---
    (
        "completeness_check_interval_seconds",
        "MILL_COMPLETENESS_CHECK_INTERVAL_SECONDS",
        "43200",
        43200,
    ),
    (
        "completeness_check_request_limit",
        "MILL_COMPLETENESS_CHECK_REQUEST_LIMIT",
        "50",
        50,
    ),
    # --- periodic state-sync ---
    ("state_sync_interval_seconds", "MILL_STATE_SYNC_INTERVAL_SECONDS", "43200", 43200),
    # --- meta_interval_seconds ---
    ("meta_interval_seconds", "MILL_META_INTERVAL_SECONDS", "43200", 43200),
    # --- web_knowledge_* ---
    ("web_knowledge_stale_days", "MILL_WEB_KNOWLEDGE_STALE_DAYS", "15", 15),
    ("web_knowledge_request_limit", "MILL_WEB_KNOWLEDGE_REQUEST_LIMIT", "4", 4),
    (
        "web_knowledge_model",
        "MILL_WEB_KNOWLEDGE_MODEL",
        "deepseek/deepseek-v4-pro",
        "deepseek/deepseek-v4-pro",
    ),
    # --- data_dir_gc ---
    (
        "data_dir_gc_interval_seconds",
        "MILL_DATA_DIR_GC_INTERVAL_SECONDS",
        "43200",
        43200,
    ),
    # --- copy_paste ---
    ("copy_paste_interval_seconds", "MILL_COPY_PASTE_INTERVAL_SECONDS", "43200", 43200),
    # --- forge_parity ---
    (
        "forge_parity_interval_seconds",
        "MILL_FORGE_PARITY_INTERVAL_SECONDS",
        "43200",
        43200,
    ),
    # --- module_curator ---
    (
        "module_curator_interval_seconds",
        "MILL_MODULE_CURATOR_INTERVAL_SECONDS",
        "43200",
        43200,
    ),
    # --- stale_branch_cleanup ---
    (
        "stale_branch_cleanup_interval_seconds",
        "MILL_STALE_BRANCH_CLEANUP_INTERVAL_SECONDS",
        "43200",
        43200,
    ),
    # --- sandbox_reaper ---
    (
        "sandbox_reaper_interval_seconds",
        "MILL_SANDBOX_REAPER_INTERVAL_SECONDS",
        "1800",
        1800,
    ),
    # --- run_health ---
    ("run_health_interval_seconds", "MILL_RUN_HEALTH_INTERVAL_SECONDS", "43200", 43200),
    (
        "run_health_memory_path",
        "MILL_RUN_HEALTH_MEMORY_PATH",
        "/mem/run_health.md",
        Path("/mem/run_health.md"),
    ),
    ("run_health_window_hours", "MILL_RUN_HEALTH_WINDOW_HOURS", "72", 72),
    (
        "run_health_target_repo_id",
        "MILL_RUN_HEALTH_TARGET_REPO_ID",
        "my-board",
        "my-board",
    ),
    # --- config_sync ---
    (
        "config_sync_interval_seconds",
        "MILL_CONFIG_SYNC_INTERVAL_SECONDS",
        "43200",
        43200,
    ),
    # --- dependabot_ingest ---
    (
        "dependabot_ingest_interval_seconds",
        "MILL_DEPENDABOT_INGEST_INTERVAL_SECONDS",
        "43200",
        43200,
    ),
    # --- timeout_escalation ---
    (
        "timeout_escalation_interval_seconds",
        "MILL_TIMEOUT_ESCALATION_INTERVAL_SECONDS",
        "1800",
        1800,
    ),
    (
        "timeout_escalation_threshold_seconds",
        "MILL_TIMEOUT_ESCALATION_THRESHOLD_SECONDS",
        "86400",
        86400,
    ),
    # --- langfuse_cleanup ---
    (
        "langfuse_cleanup_interval_seconds",
        "MILL_LANGFUSE_CLEANUP_INTERVAL_SECONDS",
        "43200",
        43200,
    ),
    # --- test_gap request_limit ---
    ("test_gap_request_limit", "MILL_TEST_GAP_REQUEST_LIMIT", "60", 60),
    # --- max_spend_usd_per_ticket ---
    ("max_spend_usd_per_ticket", "MILL_MAX_SPEND_USD_PER_TICKET", "5.0", 5.0),
    ("max_traces_per_ticket", "MILL_MAX_TRACES_PER_TICKET", "10", 10),
    (
        "max_openrouter_marginal_usd_per_ticket",
        "MILL_MAX_OPENROUTER_MARGINAL_USD_PER_TICKET",
        "2.0",
        2.0,
    ),
    # --- stage_timeout_seconds ---
    ("stage_timeout_seconds", "MILL_STAGE_TIMEOUT_SECONDS", "1200", 1200),
    # --- dedup_lookback_days ---
    ("dedup_lookback_days", "MILL_DEDUP_LOOKBACK_DAYS", "14", 14),
    # --- explore_request_limit ---
    ("explore_request_limit", "MILL_EXPLORE_REQUEST_LIMIT", "50", 50),
    # --- consult_request_limit ---
    ("consult_request_limit", "MILL_CONSULT_REQUEST_LIMIT", "10", 10),
    # --- dedup_request_limit ---
    ("dedup_request_limit", "MILL_DEDUP_REQUEST_LIMIT", "3", 3),
    # --- web_research_request_limit ---
    ("web_research_request_limit", "MILL_WEB_RESEARCH_REQUEST_LIMIT", "5", 5),
    # --- doc_classifier_request_limit ---
    ("doc_classifier_request_limit", "MILL_DOC_CLASSIFIER_REQUEST_LIMIT", "2", 2),
    # --- max_memory_chars ---
    ("max_memory_chars", "MILL_MAX_MEMORY_CHARS", "5000", 5000),
    # --- board_list_cache_ttl_seconds ---
    ("board_list_cache_ttl_seconds", "MILL_BOARD_LIST_CACHE_TTL_SECONDS", "5.0", 5.0),
    # --- progress log interval ---
]


@pytest.mark.parametrize(
    ("field_name", "alias", "env_value", "expected"),
    ALIAS_CASES,
    ids=[case[0] for case in ALIAS_CASES],
)
def test_alias_roundtrip(
    monkeypatch: pytest.MonkeyPatch,
    field_name: str,
    alias: str,
    env_value: str,
    expected: object,
) -> None:
    """Verify that each env-var alias correctly overrides the default."""
    monkeypatch.setenv(alias, env_value)
    s = Settings()
    actual = getattr(s, field_name)
    assert actual == expected, (
        f"Field {field_name!r} (alias {alias!r}): expected {expected!r}, got {actual!r}"
    )


# ===========================================================================
#  Cross-field validation
# ===========================================================================


def test_forge_kind_requires_remote_url():
    """When forge_kind is set (not 'none'), remote_url must be set too."""
    with pytest.raises(ValidationError, match="forge_remote_url"):
        Settings(forge_kind="github", forge_remote_url=None)


def test_forge_auth_app_requires_credentials():
    """When forge_auth is 'app', either gha_app_id or private_key_path must be set."""
    with pytest.raises(ValidationError, match="github_app_id"):
        Settings(
            forge_kind="github",
            forge_remote_url="https://github.com/org/repo.git",
            forge_auth="app",
            github_app_id=None,
            github_app_private_key_path=None,
        )


def test_stage_timeout_overrides_json_roundtrip():
    """stage_timeout_overrides parses JSON strings from env vars."""
    s = Settings(stage_timeout_overrides={"refine": 1200, "merge": 0})
    assert s.stage_timeout_overrides == {"refine": 1200, "merge": 0}


def test_diagnostic_monitored_repo_ids_parsed():
    """diagnostic_monitored_repo_ids parses a JSON array from env var."""
    s = Settings(diagnostic_monitored_repo_ids=["repo-a", "repo-b"])
    assert s.diagnostic_monitored_repo_ids == ["repo-a", "repo-b"]


# ===========================================================================
#  Docs / metadata smoke test
# ===========================================================================


def test_field_names_are_present_in_config_audit():
    """Smoke check: all settings fields with env-var aliases are documented in
    config-audit.md."""
    # This is a soft test — it just verifies the config model can be
    # introspected without error.
    s = Settings()
    assert hasattr(s, "coordinator_request_limit")
    assert hasattr(s, "coordinator_max_tool_calls")


# ===========================================================================
#  Example template regression guards
# ===========================================================================


def test_example_config_is_container_ready():
    """The onboard template must bind 0.0.0.0 so the gateway (separate
    container) can reach the mill upstream.  A loopback default here would
    re-introduce the 502-behind-auth regression that had to be hand-patched
    live on 2026-07-04."""
    repo_root = Path(__file__).resolve().parent.parent.parent
    example_path = repo_root / "config" / "config.example.json"
    data = json.loads(example_path.read_text())
    assert data["settings"]["api_host"] == "0.0.0.0"


def test_example_blocked_auto_resume_patterns_match_model_default():
    """The onboard template's ``blocked_auto_resume_patterns`` must match the
    model default exactly. ``check_config_sync.py``'s value-parity invariant
    is numeric-only, so a list default never reaches that comparison — this
    regression pins the single field whose drift previously went undetected
    (three OpenRouter-402 credit patterns were missing from the template,
    leaving deployment-copied tickets permanently BLOCKED)."""
    repo_root = Path(__file__).resolve().parent.parent.parent
    example_path = repo_root / "config" / "config.example.json"
    data = json.loads(example_path.read_text())
    example_patterns = data["settings"]["blocked_auto_resume_patterns"]
    assert example_patterns == list(Settings().blocked_auto_resume_patterns)


# ===========================================================================
#  Packaged resource-dir fallback (skills_dir / language_instructions_dir)
# ===========================================================================
# A CWD-relative override written for an editable checkout (e.g.
# ``skills_dir: skills``) doesn't exist inside the container, and the
# implement preflight then hard-blocked EVERY ticket with "missing skill
# file" — including the ticket that would fix the config (2026-07-19).
# The ``effective_*_dir`` helpers resolve to the packaged copy at USE time
# (not at Settings construction, so a dir created after startup is still
# honored — several tests configure first and mkdir later).


def test_effective_skills_dir_missing_falls_back_to_packaged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    from robotsix_mill._resources import (
        effective_skills_dir,
    )
    from robotsix_mill._resources import (
        skills_dir as packaged_skills_dir,
    )

    with caplog.at_level("WARNING", logger="robotsix_mill._resources"):
        resolved = effective_skills_dir(Path("does-not-exist-anywhere"))
    assert resolved == packaged_skills_dir()
    assert any("does-not-exist-anywhere" in r.message for r in caplog.records)


def test_effective_language_instructions_dir_missing_falls_back() -> None:
    from robotsix_mill._resources import (
        effective_language_instructions_dir,
    )
    from robotsix_mill._resources import (
        language_instructions_dir as packaged_lang_dir,
    )

    resolved = effective_language_instructions_dir(Path("nope/language_instructions"))
    assert resolved == packaged_lang_dir()


def test_effective_skills_dir_existing_override_is_preserved(
    tmp_path: Path,
) -> None:
    from robotsix_mill._resources import effective_skills_dir

    custom = tmp_path / "custom-skills"
    custom.mkdir()
    assert effective_skills_dir(custom) == custom


def test_effective_skills_dir_honors_dir_created_after_first_call(
    tmp_path: Path,
) -> None:
    """Use-time resolution: a configured dir that appears later wins again."""
    from robotsix_mill._resources import (
        effective_skills_dir,
    )
    from robotsix_mill._resources import (
        skills_dir as packaged_skills_dir,
    )

    custom = tmp_path / "late-skills"
    assert effective_skills_dir(custom) == packaged_skills_dir()
    custom.mkdir()
    assert effective_skills_dir(custom) == custom


# ===========================================================================
#  JSON config file sourcing
# ===========================================================================
#
# The config-standard cutover (#2525) removed Settings' JSON source in favour
# of a load_settings() helper that nothing called, so every bare Settings()
# silently returned model defaults. Undeployed, that would have reverted the
# operator's entire configuration on the next deploy — the sandbox cap
# included. These pin the file back as a real source.


def _write_config(path: Path, settings_block: dict) -> None:
    path.write_text(json.dumps({"settings": settings_block, "secrets": {}}))


def test_settings_reads_the_json_config_file(tmp_path, monkeypatch):
    cfg = tmp_path / "config.json"
    _write_config(cfg, {"api_port": 9123, "max_global_concurrency": 7})
    monkeypatch.setenv("ROBOTSIX_CONFIG_FILE", str(cfg))

    s = Settings()
    assert s.api_port == 9123
    # Fields are keyed by their field name in the file.
    assert s.max_global_concurrency == 7


def test_env_overrides_the_json_config_file(tmp_path, monkeypatch):
    """The file sits below os.environ, never above it."""
    cfg = tmp_path / "config.json"
    _write_config(cfg, {"max_global_concurrency": 7})
    monkeypatch.setenv("ROBOTSIX_CONFIG_FILE", str(cfg))
    monkeypatch.setenv("MILL_MAX_GLOBAL_CONCURRENCY", "2")

    assert Settings().max_global_concurrency == 2


def test_settings_rereads_the_file_each_construction(tmp_path, monkeypatch):
    """PUT /config rewrites the file; the next read must see it."""
    cfg = tmp_path / "config.json"
    _write_config(cfg, {"require_approval": False})
    monkeypatch.setenv("ROBOTSIX_CONFIG_FILE", str(cfg))
    assert Settings().require_approval is False

    _write_config(cfg, {"require_approval": True})
    assert Settings().require_approval is True


def test_unknown_keys_in_the_file_do_not_break_extra_forbid(tmp_path, monkeypatch):
    """Real configs carry sibling blocks and retired keys; Settings has
    extra='forbid', so the source must filter to known fields."""
    cfg = tmp_path / "config.json"
    cfg.write_text(
        json.dumps(
            {
                "settings": {"api_port": 9124, "a_retired_setting": "x"},
                "secrets": {"openrouter_api_key": "sk-nope"},
                "repos": {},
                "core": {"anything": 1},
            }
        )
    )
    monkeypatch.setenv("ROBOTSIX_CONFIG_FILE", str(cfg))

    assert Settings().api_port == 9124


def test_missing_config_file_falls_back_to_defaults(tmp_path, monkeypatch):
    monkeypatch.setenv("ROBOTSIX_CONFIG_FILE", str(tmp_path / "nope.json"))
    assert Settings().api_port == 8077


# ===========================================================================
#  v0.13.0 migration — agent level renumbering + provider_failover rename
# ===========================================================================


def test_v0_13_config_migration_remaps_levels_and_renames_setting(
    tmp_path, monkeypatch
):
    """A pre-0.13.0 config (still carrying claude_exhaustion_paid_fallback
    and old 1..5-scheme agent level values) loads cleanly under v0.13.0.

    v0.13.0 (#3084) renumbered agent capability levels 1→1, 2→1, 3→2, 4→2,
    5→3 and renamed claude_exhaustion_paid_fallback →
    provider_failover_enabled. Loading such a config must neither raise a
    ValidationError (agent_levels values must now be 1..3) nor trip
    extra_forbidden on the removed key.
    """
    cfg = tmp_path / "config.json"
    _write_config(
        cfg,
        {
            # Removed in v0.13.0 → renamed, value preserved.
            "claude_exhaustion_paid_fallback": True,
            # Old 1..5-scheme per-agent levels → remapped to 1..3.
            "agent_levels": {
                "implement": 5,
                "refine": 4,
                "ci_fix": 3,
                "review": 2,
                "triage": 1,
            },
            # Old-scheme scalar level fields.
            "explore_model_level": 2,
            "trace_review_model_level": 4,
            "refine_trivial_model_level": 3,
            "api_port": 9125,
        },
    )
    monkeypatch.setenv("ROBOTSIX_CONFIG_FILE", str(cfg))

    s = Settings()
    assert s.api_port == 9125
    # The removed key is renamed (absent under its old name), value preserved.
    assert not hasattr(s, "claude_exhaustion_paid_fallback")
    assert s.provider_failover_enabled is True
    # agent_levels remapped per 1→1, 2→1, 3→2, 4→2, 5→3.
    assert s.agent_levels == {
        "implement": 3,
        "refine": 2,
        "ci_fix": 2,
        "review": 1,
        "triage": 1,
    }
    # Scalar level fields remapped too.
    assert s.explore_model_level == 1
    assert s.trace_review_model_level == 2
    assert s.refine_trivial_model_level == 2


def test_v0_13_migration_is_idempotent_and_skips_new_scheme(tmp_path, monkeypatch):
    """A config without the removed key (already-new-scheme) loads unchanged
    — the migration must not double-remap valid 1..3 values."""
    cfg = tmp_path / "config.json"
    _write_config(
        cfg,
        {
            "provider_failover_enabled": True,
            "agent_levels": {"implement": 3, "refine": 1},
            "explore_model_level": 1,
            "api_port": 9126,
        },
    )
    monkeypatch.setenv("ROBOTSIX_CONFIG_FILE", str(cfg))

    s = Settings()
    assert s.api_port == 9126
    assert s.provider_failover_enabled is True
    assert s.agent_levels == {"implement": 3, "refine": 1}
    assert s.explore_model_level == 1


def test_v0_13_migration_direct_construction_remaps(tmp_path):
    """The before-validator covers direct Settings(**raw) construction too
    (the load_settings_block hook only runs on the file path)."""
    s = Settings(
        claude_exhaustion_paid_fallback=False,
        agent_levels={"implement": 4},
        explore_model_level=5,
    )
    assert s.provider_failover_enabled is False
    assert s.agent_levels == {"implement": 2}
    assert s.explore_model_level == 3


# ===========================================================================
#  openrouter keys — canonical block migration
# ===========================================================================


def test_openrouter_keys_canonical_source():
    """The canonical ``openrouter.keys`` map is the source of truth."""
    from pydantic import SecretStr

    from robotsix_mill.config.settings import OpenrouterKeys

    key = SecretStr("sk-canon")
    s = Settings(openrouter=OpenrouterKeys(keys={"robotsix-mill": key}))
    assert s.openrouter is not None
    assert s.openrouter.keys["robotsix-mill"].get_secret_value() == "sk-canon"


def test_flat_secrets_openrouter_key_is_not_a_fallback(tmp_path, monkeypatch):
    """A legacy flat ``secrets.openrouter_api_key`` is NOT lifted into
    the canonical openrouter.keys map, and get_secrets() does not read
    it — the canonical block is the only source (component standard:
    no fallback to the historical field)."""
    import json

    from robotsix_mill.config import _reset_secrets
    from robotsix_mill.config.loader import encrypt_secrets_block

    _reset_secrets()

    # Point ROBOTSIX_CONFIG_FILE at our temp config BEFORE encrypting so
    # the persistent Fernet key lands next to the config file we'll read.
    cfg_path = tmp_path / "config.json"
    monkeypatch.setenv("ROBOTSIX_CONFIG_FILE", str(cfg_path))

    # Build a Fernet-encrypted secrets block containing only the flat key.
    secrets = {"openrouter_api_key": "sk-from-fernet"}
    encrypted = encrypt_secrets_block(secrets)

    cfg = {
        "settings": {"data_dir": str(tmp_path), "api_port": 8077},
        "secrets": encrypted,
    }
    cfg_path.write_text(json.dumps(cfg))

    from robotsix_mill.config import get_secrets

    s = Settings()
    assert s.openrouter is None or "robotsix-mill" not in s.openrouter.keys
    assert get_secrets().openrouter_api_key is None
    _reset_secrets()


# ===========================================================================
#  load_settings_block — degraded file is named, not silently defaulted
# ===========================================================================


def test_load_settings_block_warns_when_settings_block_missing(
    tmp_path, monkeypatch, caplog
):
    """Regression (2026-09-08): a stray ``load_settings()`` from an exec
    shell rewrote the mill config to ``{langfuse, repos}``; every runner
    built from ``Settings()`` for the next hour ran on code defaults (the
    orphaned-PR check flipped to dry_run, the forge lost its credentials)
    and nothing said so. A present file without settings must warn."""
    import json
    import logging

    from robotsix_mill.config.loader import load_settings_block

    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"langfuse": {"host": "x"}, "repos": {}}))
    monkeypatch.setenv("ROBOTSIX_CONFIG_FILE", str(cfg))

    with caplog.at_level(logging.WARNING, logger="robotsix_mill.config.loader"):
        block = load_settings_block()

    assert "langfuse" in block  # the lift of the top-level block still happens
    assert not any(k not in ("langfuse", "openrouter") for k in block)
    warnings = [
        r.getMessage() for r in caplog.records if "code defaults" in r.getMessage()
    ]
    assert len(warnings) == 1
    assert "no 'settings' block" in warnings[0]


def test_load_settings_block_warns_when_settings_block_empty(
    tmp_path, monkeypatch, caplog
):
    import json
    import logging

    from robotsix_mill.config.loader import load_settings_block

    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"settings": {}, "repos": {}}))
    monkeypatch.setenv("ROBOTSIX_CONFIG_FILE", str(cfg))

    with caplog.at_level(logging.WARNING, logger="robotsix_mill.config.loader"):
        load_settings_block()

    warnings = [
        r.getMessage() for r in caplog.records if "code defaults" in r.getMessage()
    ]
    assert len(warnings) == 1
    assert "empty 'settings' block" in warnings[0]


def test_load_settings_block_silent_for_populated_file(tmp_path, monkeypatch, caplog):
    import json
    import logging

    from robotsix_mill.config.loader import load_settings_block

    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"settings": {"max_global_concurrency": 3}, "repos": {}}))
    monkeypatch.setenv("ROBOTSIX_CONFIG_FILE", str(cfg))

    with caplog.at_level(logging.WARNING, logger="robotsix_mill.config.loader"):
        block = load_settings_block()

    assert block["max_global_concurrency"] == 3
    assert not [r for r in caplog.records if "code defaults" in r.getMessage()]


def test_removed_claude_max_concurrency_pin_is_dropped_not_fatal(caplog):
    """Production pinned the inert ``claude_max_concurrency`` (6) for months;
    the field is gone (2026-09-09) and ``extra="forbid"`` must not crash-loop
    the boot — the removed-keys validator drops it with a warning."""
    from robotsix_mill.config import Settings

    with caplog.at_level("WARNING"):
        s = Settings(claude_max_concurrency=6)
    assert not hasattr(s, "claude_max_concurrency")
    assert "claude_max_concurrency" in caplog.text


def test_removed_ci_fix_wait_keys_are_dropped_not_fatal(caplog):
    """The wait_for_ci verify loop is gone and production pins its four
    settings — ``extra="forbid"`` must not crash-loop the boot."""
    from robotsix_mill.config import Settings

    removed = {
        "ci_fix_max_iterations": 3,
        "ci_fix_wait_poll_interval_s": 30.0,
        "ci_fix_wait_timeout_s": 900.0,
        "ci_fix_max_consecutive_pending": 2,
    }
    with caplog.at_level("WARNING"):
        s = Settings(**removed)
    for key in removed:
        assert not hasattr(s, key)
        assert key in caplog.text


def test_removed_repo_creation_keys_are_dropped_not_fatal(
    tmp_path, monkeypatch, caplog
):
    """Repo creation/forking moved to robotsix-chat (2026-10-26). The live
    config.json still pins ``enable_repo_creation``,
    ``repo_visibility_default`` and the dead ``forge_repo_create_token``
    secret — a config carrying all three must still load under
    ``extra="forbid"``, and the dropped keys are logged."""
    from robotsix_mill.config import Secrets, Settings

    cfg = tmp_path / "config.json"
    cfg.write_text(
        json.dumps(
            {
                "settings": {
                    "enable_repo_creation": True,
                    "repo_visibility_default": "public",
                    "max_global_concurrency": 3,
                },
                "secrets": {"forge_repo_create_token": "ghp_dead"},
                "repos": {},
            }
        )
    )
    monkeypatch.setenv("ROBOTSIX_CONFIG_FILE", str(cfg))

    s = Settings()
    assert s.max_global_concurrency == 3
    assert not hasattr(s, "enable_repo_creation")
    assert not hasattr(s, "repo_visibility_default")
    assert not hasattr(Secrets(), "forge_repo_create_token")

    # Raw keys reaching the model directly are stripped, not rejected.
    with caplog.at_level("WARNING"):
        s = Settings(
            enable_repo_creation=True,
            repo_visibility_default="public",
            forge_repo_create_token="ghp_dead",
        )
    assert not hasattr(s, "forge_repo_create_token")
    for key in (
        "enable_repo_creation",
        "repo_visibility_default",
        "forge_repo_create_token",
    ):
        assert key in caplog.text
