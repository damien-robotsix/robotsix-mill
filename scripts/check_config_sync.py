#!/usr/bin/env python3
"""Deterministic config-surface drift checker for robotsix-mill.

Usage (from the repo root):
    python scripts/check_config_sync.py

Cross-references the live source-of-truth objects — never re-parses
source — to catch config drift that the heuristic ``config_sync`` LLM
agent would otherwise only notice on its next daily pass:

    * ``config/config.example.json`` — the committed single-file config
      template.  Its ``settings`` keys are the canonical Settings
      surface; its ``secrets`` keys are the Secrets template.
    * ``robotsix_mill.config.Settings`` / ``Secrets`` — the Pydantic-v2
      models (introspected via ``model_fields``).

Invariants (each contributes drift lines; the run fails if any fire):

    1. Every ``settings`` key in ``config/config.example.json`` is a
       real ``Settings`` field name or alias, unless listed in
       ``_SETTINGS_KEYS_NOT_IN_MODEL``.
    2. Every ``Settings`` model field name or alias must appear as a
       key in ``config/config.example.json`` ``settings``, except those
       listed in ``_MODEL_FIELDS_NOT_IN_JSON``.
    3. The keys of the ``secrets:`` block in ``config/config.example.json``
       equal the user-configurable ``Secrets`` fields, modulo
       ``_SECRETS_NOT_IN_EXAMPLE``.
    4. Code-comment ``# Default N`` annotations match the actual
       ``Field(default=N)`` of the corresponding model field.
    5. For every ``Settings`` field whose ``Field.default`` is numeric
       (int/float, excluding bool), a non-empty ``list``/``tuple`` (any
       non-empty ``collections.abc.Sequence``), or a ``str``/``pathlib.Path``
       and whose key appears in ``config/config.example.json``
       ``settings``, the committed JSON value equals the model default
       (sequences are compared element-wise, order-sensitive; string/Path
       defaults are compared via ``str(default)``), unless the field is
       listed in ``_SETTINGS_VALUE_PARITY_EXCEPTIONS`` (numeric/string/Path)
       or ``_SETTINGS_LIST_VALUE_PARITY_EXCEPTIONS`` (list/tuple).  Bool
       defaults are never compared.

This script is meant to be invoked from the repo root (which CI and the
``validate-config-sync`` pre-commit hook both guarantee).

Exit codes:
    0 — every invariant holds; the config surfaces are in sync.
    1 — at least one invariant fired; details are printed to stderr.
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Sequence
from pathlib import Path

# Ensure both the repo root and src/ are importable so 'import
# robotsix_mill' works when run as a flat script.
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
_SRC = _REPO_ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

_CONFIG_EXAMPLE_JSON = _REPO_ROOT / "config" / "config.example.json"


# ---------------------------------------------------------------------------
#  Explicit, commented exception sets
# ---------------------------------------------------------------------------
# Imported from the shared authoritative module so the CI check and the
# periodic agent cannot disagree about the same repo state.  The
# rationales live in MODEL_FIELDS_NOT_IN_JSON_RATIONALES in the same
# module and are consumed by the agent prompt.
from robotsix_mill.config._sync_allowlists import (
    MODEL_FIELDS_NOT_IN_JSON as _MODEL_FIELDS_NOT_IN_JSON,
)
from robotsix_mill.config._sync_allowlists import (
    SECRETS_NOT_IN_EXAMPLE as _SECRETS_NOT_IN_EXAMPLE,
)
from robotsix_mill.config._sync_allowlists import (
    SETTINGS_KEYS_NOT_IN_MODEL as _SETTINGS_KEYS_NOT_IN_MODEL,
)
from robotsix_mill.config._sync_allowlists import (
    SETTINGS_LIST_VALUE_PARITY_EXCEPTIONS as _SETTINGS_LIST_VALUE_PARITY_EXCEPTIONS,
)
from robotsix_mill.config._sync_allowlists import (
    SETTINGS_VALUE_PARITY_EXCEPTIONS as _SETTINGS_VALUE_PARITY_EXCEPTIONS,
)

# Source files scanned for code-comment "Default N" annotations (invariant 4).
# Each path is relative to the repo root.
_COMMENT_DEFAULT_SOURCES: tuple[str, ...] = (
    "src/robotsix_mill/config/_settings_periodic.py",
    "src/robotsix_mill/config/_settings_core.py",
)

# Regex matching a comment line that states a numeric default value.
# Capture group 1 = the claimed default integer.  The trailing-punctuation
# guard (end-of-line, parentheses, equals, commas, or various dash forms)
# rejects human-language durations like "Default 7 days" while accepting
# machine-readable annotations like "Default 604800 (7 days)" or
# "Default 500 — high enough …".
_COMMENT_DEFAULT_RE = re.compile(
    r"^\s*#\s+.*\bDefault\s+(\d+)\s*(?:$|[=(,\u2013\u2014\u2015\-])"
)

# Regex capturing a field name and its type annotation on a ``field: type =
# Field(…)`` line.  After a "Default N" comment we look ahead for the
# next field definition to resolve which field the comment belongs to.
_FIELD_DEF_RE = re.compile(r"^\s*(\w+)\s*:\s*[^=]+\s*=\s*Field\(")

# ---------------------------------------------------------------------------
#  Pure helpers (parameterised so synthetic cases need no monkeypatching)
# ---------------------------------------------------------------------------


def build_valid_settings_names(model: type) -> set[str]:
    """Return the union of every ``model`` field name, alias, and validation_alias."""
    from pydantic import AliasChoices

    names: set[str] = set()
    for name, field in model.model_fields.items():
        names.add(name)
        if field.alias:
            names.add(field.alias)
        va = field.validation_alias
        if isinstance(va, AliasChoices):
            for choice in va.choices:
                names.add(str(choice))
        elif va is not None:
            names.add(str(va))
    return names


def check_settings_keys_in_model(
    example_keys: set[str],
    valid_names: set[str],
    exceptions: frozenset[str],
) -> list[str]:
    """Invariant 1: every settings key must be a real field name/alias."""
    drift: list[str] = []
    for key in sorted(example_keys):
        if key in exceptions:
            continue
        if key not in valid_names:
            drift.append(
                f"config.example.json settings key {key!r} is not a "
                "Settings field name or alias"
            )
    return drift


def check_model_fields_in_json(
    model: type,
    example_keys: set[str],
    exceptions: frozenset[str],
) -> list[str]:
    """Invariant 2: every Settings field must appear in the JSON settings."""
    drift: list[str] = []
    for name, field in model.model_fields.items():
        if name in exceptions:
            continue
        if name in example_keys:
            continue
        if field.alias and field.alias in example_keys:
            continue
        drift.append(
            f"Settings field {name!r} has no entry in "
            "config.example.json settings and is not in the exception set"
        )
    return drift


def check_secrets_example(
    example_keys: set[str],
    secrets_fields: set[str],
    exceptions: frozenset[str],
) -> list[str]:
    """Invariant 3: secrets-block keys == user-configurable Secrets fields."""
    expected = secrets_fields - exceptions
    drift: list[str] = []
    for key in sorted(example_keys - expected):
        drift.append(
            "config.example.json secrets key is not a user-configurable "
            f"Secrets field: {key}"
        )
    for field in sorted(expected - example_keys):
        drift.append(
            f"Secrets field missing from config.example.json secrets block: {field}"
        )
    return drift


def check_settings_value_parity(
    model: type,
    settings_example: dict[str, object],
    exceptions: frozenset[str],
) -> list[str]:
    """Invariant 5: numeric, list-valued, or string/Path ``Field(default=…)``
    entries must equal the corresponding ``config.example.json``
    ``settings`` value.

    Only fields whose model default is a real number (``int`` or
    ``float``, excluding ``bool`` — a feature toggle is not an interval),
    a non-empty ``Sequence`` (``list`` or ``tuple``; compared element-wise,
    order-sensitive), or a ``str``/``pathlib.Path`` (compared via
    ``str(default)``) and whose key
    is present in the template are compared.  Absence from the template is
    invariant 2's concern; an incomparable template value (a non-numeric
    JSON value next to a numeric default, a non-list JSON value next to a
    sequence default, or a non-string JSON value next to a string/Path default)
    is skipped.  Fields in ``exceptions`` document an intentional
    divergence and are ignored.
    """

    drift: list[str] = []
    for name, field in model.model_fields.items():
        if name in exceptions:
            continue
        comparable = _comparable_default(field.default)
        if comparable is None:
            continue
        kind, comparable_value = comparable
        key = _resolve_template_key(name, field, settings_example)
        if key is None:
            continue  # not in template — invariant 2 owns absence
        json_value = settings_example[key]
        if not _json_value_comparable(kind, json_value):
            continue  # template value of incompatible shape — not comparable
        if json_value != comparable_value:
            drift.append(
                f"config.example.json settings {key!r} = {json_value} "
                f"but Settings.{name} Field(default={field.default})"
            )
    return drift


def _comparable_default(default: object) -> tuple[str, object] | None:
    """Return ``(kind, comparable_value)`` for a comparable default else None.

    ``kind`` is one of ``number``, ``list``, or ``string`` and drives the
    template-value compatibility check.  ``bool`` defaults are excluded
    (bool subclasses int, and a feature toggle is not an interval); only
    literal non-empty ``Sequence`` defaults (``list`` or ``tuple``) are
    compared (an empty sequence or a ``default_factory`` is not a drift
    signal), mapped via ``list(default)`` so tuples compare element-wise,
    order-sensitive against a JSON array; ``str``/``Path`` defaults
    are compared via ``str()`` so a Path setting can no longer drift
    silently (a bare ``json_value != default`` would compare a str against
    a Path and always look like drift).  The ``str``/``Path`` arm runs
    before the ``Sequence`` arm so a ``str`` default is compared as a
    string, never as a sequence of characters.
    """
    if isinstance(default, bool):
        return None
    if isinstance(default, (int, float)):
        return ("number", default)
    if isinstance(default, (str, Path)):
        return ("string", str(default))
    if isinstance(default, Sequence) and len(default) > 0:
        return ("list", list(default))
    return None


def _resolve_template_key(
    name: str,
    field: object,
    settings_example: dict[str, object],
) -> str | None:
    """Return the ``settings_example`` key for ``name`` (or its alias), else None."""
    if name in settings_example:
        return name
    if field.alias and field.alias in settings_example:
        return field.alias
    return None


def _json_value_comparable(kind: str, json_value: object) -> bool:
    """True when ``json_value`` is comparable against a ``kind`` default."""
    if kind == "number":
        return not isinstance(json_value, bool) and isinstance(json_value, (int, float))
    if kind == "list":
        return isinstance(json_value, list)
    return isinstance(json_value, str)


def _parse_comment_defaults(
    source_path: Path,
) -> list[tuple[str, int, int]]:
    """Parse one source file for code-comment "Default N" annotations.

    Returns a list of ``(field_name, claimed_default, line_number)``
    tuples.  Each tuple represents a comment like ``# … Default 86400
    (daily).`` followed (within a few lines) by a field definition
    whose ``Field(default=…)`` we can cross-check.

    A comment whose field cannot be resolved is silently skipped.
    """

    text = source_path.read_text(encoding="utf-8")
    lines = text.splitlines()
    results: list[tuple[str, int, int]] = []

    for i, line in enumerate(lines):
        m = _COMMENT_DEFAULT_RE.search(line)
        if m is None:
            continue
        claimed = int(m.group(1))

        # Walk forward from the comment to find the next field
        # definition.  We search up to 15 lines ahead — any comment
        # farther from its field is likely an orphan.
        field_name: str | None = None
        for j in range(i + 1, min(i + 16, len(lines))):
            fm = _FIELD_DEF_RE.match(lines[j])
            if fm:
                field_name = fm.group(1)
                break

        if field_name is None:
            continue

        results.append((field_name, claimed, i + 1))  # 1-indexed

    return results


def check_comment_defaults(settings_model: type) -> list[str]:
    """Invariant 4: every code-comment "Default N" must match the
    actual ``Field(default=N)`` on the corresponding model field."""

    drift: list[str] = []
    for rel_path in _COMMENT_DEFAULT_SOURCES:
        source_path = _REPO_ROOT / rel_path
        if not source_path.is_file():
            drift.append(f"comment-default source file not found: {rel_path}")
            continue

        for field_name, claimed, lineno in _parse_comment_defaults(source_path):
            model_field = settings_model.model_fields.get(field_name)
            if model_field is None:
                drift.append(
                    f"{rel_path}:{lineno}: comment says Default {claimed} "
                    f"but field {field_name!r} is not in the Settings model"
                )
                continue

            actual = model_field.default
            if not isinstance(actual, int):
                continue  # non-numeric default — not comparable

            if actual != claimed:
                drift.append(
                    f"{rel_path}:{lineno}: comment says Default {claimed} "
                    f"but {field_name} Field(default={actual})"
                )

    return drift


def collect_drift() -> list[str]:
    """Load the real on-disk surfaces and run every invariant."""
    from robotsix_mill.config import Secrets, Settings

    with open(_CONFIG_EXAMPLE_JSON, encoding="utf-8") as fh:
        config_example = json.load(fh)
    if not isinstance(config_example, dict):
        return ["config.example.json is not a JSON object"]

    settings_example = config_example.get("settings", {})
    if not isinstance(settings_example, dict):
        return ["config.example.json settings key is not a JSON object"]

    secrets_example = config_example.get("secrets", {})
    if not isinstance(secrets_example, dict):
        secrets_example = {}

    valid_names = build_valid_settings_names(Settings)
    example_settings_keys = set(settings_example)
    secrets_fields = set(Secrets.model_fields)
    example_secrets_keys = set(secrets_example)

    drift: list[str] = []
    drift += check_settings_keys_in_model(
        example_settings_keys, valid_names, _SETTINGS_KEYS_NOT_IN_MODEL
    )
    drift += check_model_fields_in_json(
        Settings, example_settings_keys, _MODEL_FIELDS_NOT_IN_JSON
    )
    drift += check_secrets_example(
        example_secrets_keys, secrets_fields, _SECRETS_NOT_IN_EXAMPLE
    )
    drift += check_comment_defaults(Settings)
    drift += check_settings_value_parity(
        Settings,
        settings_example,
        _SETTINGS_VALUE_PARITY_EXCEPTIONS | _SETTINGS_LIST_VALUE_PARITY_EXCEPTIONS,
    )
    return drift


def main() -> int:
    drift = collect_drift()
    if drift:
        for entry in drift:
            print(f"STALE: {entry}", file=sys.stderr)
        print(
            f"FAIL: {len(drift)} config-sync drift item(s) detected",
            file=sys.stderr,
        )
        return 1

    print("config sync OK (JSON settings, secrets example all in sync)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
