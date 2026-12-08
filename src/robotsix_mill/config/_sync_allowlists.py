"""Shared allowlists for config-sync drift checking.

Used by both the deterministic CI check (``scripts/check_config_sync.py``)
and the periodic LLM agent (``src/robotsix_mill/agents/config_syncing.py``)
so the two cannot disagree about the same repo state.
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
#  Explicit, commented exception sets
# ---------------------------------------------------------------------------

# Settings keys in config.example.json that are intentionally NOT
# Settings model fields/aliases.  Each entry documents WHY.
SETTINGS_KEYS_NOT_IN_MODEL: frozenset[str] = frozenset()

# Settings model fields intentionally absent from
# ``config.example.json`` ``settings`` block.  Each field documents
# WHY it is not in the committed template.
MODEL_FIELDS_NOT_IN_JSON: frozenset[str] = frozenset(
    {
        # -- Secrets / credentials — sourced from the config.json
        #    ``secrets:`` block (Secrets model) or env vars --
        "fleet_notify_token",
        "fleet_notify_url",
        "openrouter_management_key",
        "sandbox_push_token",
        "subscriber_shared_secret",
        # -- Langfuse config — canonical block at top-level ``langfuse:``,
        #    not a flat SecretStr field --
        "langfuse",
        # -- OpenRouter config — canonical block at top-level
        #    ``openrouter:``, not a flat SecretStr field --
        "openrouter",
        # -- Repos registry — not a flat setting field --
        "repos",
        # -- Fields with no JSON entry (yet) — listed here so the
        #    invariant passes at HEAD; each should eventually gain a
        #    JSON entry or be explicitly documented as env-only --
        # -- ci-fix agent timeout: default 1800 wraps the LLM agent call
        #    inside the ci-fix stage.  Committing a JSON default would
        #    be misleading because the live value SHOULD be smaller than
        #    the worker's stage_timeout_seconds and the operator tunes
        #    it per-deployment. --
        "ci_fix_agent_timeout_seconds",
        # -- packaged resource dirs — defaults resolve via
        #    importlib.resources to machine-specific absolute paths, so a
        #    committed template value can only be wrong somewhere.  A
        #    CWD-relative template value ("skills") bricked the container
        #    on 2026-07-19 (implement preflight blocked every ticket with
        #    "missing skill file"); overrides remain available via env or
        #    a deployment's own config.json --
        "skills_dir",
        "language_instructions_dir",
    }
)

# Rationales for MODEL_FIELDS_NOT_IN_JSON entries — one per field.
# Used by the periodic agent to explain *why* a field was previously
# judged intentional, so a reviewer can reassess.
MODEL_FIELDS_NOT_IN_JSON_RATIONALES: dict[str, str] = {
    "fleet_notify_token": "Secrets / credentials — sourced from the config.json secrets: block (Secrets model) or env vars",
    "fleet_notify_url": "Secrets / credentials — sourced from the config.json secrets: block (Secrets model) or env vars",
    "openrouter_management_key": "Secrets / credentials — sourced from the config.json secrets: block (Secrets model) or env vars",
    "sandbox_push_token": "Secrets / credentials — sourced from the config.json secrets: block (Secrets model) or env vars",
    "subscriber_shared_secret": "Secrets / credentials — sourced from the config.json secrets: block (Secrets model) or env vars",
    "langfuse": "Langfuse config — canonical block at top-level langfuse:, not a flat SecretStr field",
    "openrouter": "OpenRouter config — canonical block at top-level openrouter:, not a flat SecretStr field",
    "repos": "Repos registry — not a flat setting field",
    "ci_fix_agent_timeout_seconds": "ci-fix agent timeout — default 1800 wraps the LLM agent call inside the ci-fix stage. Committing a JSON default would be misleading because the live value SHOULD be smaller than the worker's stage_timeout_seconds and the operator tunes it per-deployment",
    "skills_dir": "Packaged resource dir — default resolves via importlib.resources to machine-specific absolute paths, so a committed template value can only be wrong somewhere",
    "language_instructions_dir": "Packaged resource dir — default resolves via importlib.resources to machine-specific absolute paths",
}

# ``Secrets`` fields that are intentionally NOT user-configurable via
# the config file, so they never appear in the ``secrets:`` block of
# ``config/config.example.json``.
SECRETS_NOT_IN_EXAMPLE: frozenset[str] = frozenset()

# Settings fields whose value in ``config/config.example.json``
# ``settings`` intentionally DIFFERS from the model ``Field(default=...)``.
# Invariant 5 (value parity) tolerates these documented divergences instead
# of flagging them as drift.  Most entries are opt-in features whose code
# default is the real cadence but which the committed template ships
# DISABLED (interval ``0``) so a fresh deployment does not silently start
# running the state-mutating job until an operator opts in.  A couple are
# string/Path routing pins (a repo id, a container data dir) the template
# overrides the same way.  Each entry
# documents WHY.
SETTINGS_VALUE_PARITY_EXCEPTIONS: frozenset[str] = frozenset(
    {
        # diagnostic scan — code default 604800 (weekly); template ships 0
        #   (disabled) pending per-deployment opt-in.
        "diagnostic_interval_seconds",
        # CI-failure auto-close — code default 900; template ships 0
        #   (disabled) so it does not close tickets on a fresh deployment
        #   before the operator reviews the behaviour.
        "ci_auto_close_interval_seconds",
        # orphaned-PR cleanup — code default 86400; template ships 0
        #   (disabled): a state-mutating remote-PR sweep is opt-in.
        "orphaned_pr_check_interval_seconds",
        # stale-branch cleanup — code default 86400; template ships 0
        #   (disabled): deletes remote branches, so it is opt-in.
        "stale_branch_cleanup_interval_seconds",
        # trace-review draft routing — code default "" (empty → the
        #   registry ``robotsix-mill`` entry when present, else legacy
        #   source-repo routing); the template pins ``robotsix-mill`` so
        #   mill-machinery findings never land on a per-repo board (see
        #   docs/config/configuration.md).  Registered here so the
        #   intentional divergence is documented in one authoritative
        #   place.
        "trace_review_target_repo_id",
        # data_dir — code default Path(".data") for local development,
        #   matching the docker-compose ``./.data:/data`` bind-mount; the
        #   template ships "/data" because deployments run in a container
        #   where the data directory is always the /data volume mount (the
        #   root Dockerfile creates and owns /data, and docker-compose
        #   mounts the host .data dir there).  Registered here so the
        #   intentional divergence is documented in one authoritative
        #   place (see docs/config/configuration.md, service.data_dir).
        "data_dir",
    }
)

# Settings fields whose ``Field(default=[...])`` is a non-empty list (or
# any non-empty ``Sequence`` such as a tuple, compared element-wise,
# order-sensitive) and whose value in ``config/config.example.json``
# ``settings`` intentionally DIFFERS from the model default.  Invariant 5
# (value parity) tolerates these documented divergences instead of
# flagging them as drift.
#
# Currently empty: ``blocked_auto_resume_patterns`` (a list) and
# ``ingest_blocked_source_tags`` (a tuple) are the only sequence fields
# with a literal non-empty ``Field(default=[...])`` and both template
# values match their model defaults — the 15-vs-12 entry drift fixed in
# PR #3701 is now actively guarded by the list-value parity check, not
# just a one-off regression test.  Add an entry here only when a
# sequence field ships an intentional template divergence, with the
# same "why" comment style the numeric entries above carry.
SETTINGS_LIST_VALUE_PARITY_EXCEPTIONS: frozenset[str] = frozenset()
