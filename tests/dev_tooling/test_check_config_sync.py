"""Regression tests for scripts/check_config_sync.py.

Covers:
    * Happy path against the real on-disk surfaces — zero drift across
      ``config/config.example.json`` (its ``settings`` and ``secrets``
      blocks) / the ``Settings`` & ``Secrets`` models.
    * Each deterministic invariant detects a synthetic violation when
      fed crafted inputs (no monkeypatching of imports — the pure
      functions take their inputs as parameters).
"""

from __future__ import annotations

import json
from pathlib import Path

from tests.script_loader import load_script

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_SCRIPT_PATH = _REPO_ROOT / "scripts" / "check_config_sync.py"

_checker = load_script(_SCRIPT_PATH)

build_valid_settings_names = _checker.build_valid_settings_names
check_settings_keys_in_model = _checker.check_settings_keys_in_model
check_model_fields_in_json = _checker.check_model_fields_in_json
check_secrets_example = _checker.check_secrets_example
check_settings_value_parity = _checker.check_settings_value_parity
collect_drift = _checker.collect_drift


# ---------------------------------------------------------------------------
#  Happy path — real repo state
# ---------------------------------------------------------------------------


def test_real_repo_has_no_config_drift() -> None:
    drift = collect_drift()
    assert drift == [], f"config-sync drift detected: {drift}"


# ---------------------------------------------------------------------------
#  Invariant 1 — settings key must be a real Settings field name/alias
# ---------------------------------------------------------------------------


def test_invariant1_detects_bogus_settings_key() -> None:
    valid_names = {"model", "explore_model", "forge_kind"}
    example_keys = {"model", "bogus_key"}
    drift = check_settings_keys_in_model(
        example_keys, valid_names, exceptions=frozenset()
    )
    assert any("bogus_key" in entry for entry in drift)
    assert not any("model" in entry for entry in drift)


def test_invariant1_respects_exceptions() -> None:
    valid_names = {"model"}
    example_keys = {"model", "intentional_stray"}
    drift = check_settings_keys_in_model(
        example_keys, valid_names, exceptions=frozenset({"intentional_stray"})
    )
    assert drift == []


# ---------------------------------------------------------------------------
#  Invariant 2 — Settings field must appear in JSON settings keys
# ---------------------------------------------------------------------------


def test_invariant2_detects_model_field_not_in_example() -> None:
    """A model field not in example keys and not excepted fires drift."""
    from pydantic import BaseModel

    class M(BaseModel):
        known: str = ""
        orphan: int = 0

    example_keys = {"known"}
    drift = check_model_fields_in_json(M, example_keys, exceptions=frozenset())
    assert len(drift) == 1
    assert "orphan" in drift[0]
    assert "known" not in drift[0]


def test_invariant2_respects_exceptions() -> None:
    """A model field in the exception set is skipped."""
    from pydantic import BaseModel

    class M(BaseModel):
        known: str = ""
        orphan: int = 0

    example_keys = {"known"}
    drift = check_model_fields_in_json(
        M, example_keys, exceptions=frozenset({"orphan"})
    )
    assert drift == []


def test_invariant2_matches_field_alias() -> None:
    """A field whose alias (not name) matches an example key passes."""
    from pydantic import BaseModel, Field

    class M(BaseModel):
        known: str = ""
        env_field: int = Field(default=0, alias="ENV_FIELD")

    example_keys = {"known", "ENV_FIELD"}
    drift = check_model_fields_in_json(M, example_keys, exceptions=frozenset())
    assert drift == []


def test_invariant2_empty_when_all_covered() -> None:
    """No drift when every field is either in example or excepted."""
    from pydantic import BaseModel

    class M(BaseModel):
        a: str = ""
        b: str = ""

    example_keys = {"a"}
    drift = check_model_fields_in_json(M, example_keys, exceptions=frozenset({"b"}))
    assert drift == []


# ---------------------------------------------------------------------------
#  Invariant 3 — secrets example must equal user-configurable fields
# ---------------------------------------------------------------------------


def test_invariant3_detects_example_key_absent_from_model() -> None:
    secrets_fields = {"openrouter_api_key", "forge_token"}
    example_keys = {"openrouter_api_key", "forge_token", "stray_key"}
    drift = check_secrets_example(example_keys, secrets_fields, exceptions=frozenset())
    assert any("stray_key" in entry for entry in drift)


def test_invariant3_detects_field_missing_from_example() -> None:
    secrets_fields = {"openrouter_api_key", "forge_token"}
    example_keys = {"openrouter_api_key"}
    drift = check_secrets_example(example_keys, secrets_fields, exceptions=frozenset())
    assert any("forge_token" in entry for entry in drift)


def test_invariant3_respects_exceptions() -> None:
    secrets_fields = {"openrouter_api_key", "langfuse_public_key"}
    example_keys = {"openrouter_api_key"}
    drift = check_secrets_example(
        example_keys, secrets_fields, exceptions=frozenset({"langfuse_public_key"})
    )
    assert drift == []


# ---------------------------------------------------------------------------
#  Invariant 5 — numeric JSON value must equal the model Field default
# ---------------------------------------------------------------------------


def test_invariant5_detects_numeric_value_mismatch() -> None:
    """A numeric field whose JSON value differs from its default fires."""
    from pydantic import BaseModel, Field

    class M(BaseModel):
        interval: int = Field(default=604800)

    settings_example = {"interval": 0}
    drift = check_settings_value_parity(M, settings_example, exceptions=frozenset())
    assert len(drift) == 1
    assert "interval" in drift[0]
    assert "604800" in drift[0]


def test_invariant5_passes_when_values_match() -> None:
    """No drift when the JSON value equals the model default."""
    from pydantic import BaseModel, Field

    class M(BaseModel):
        interval: int = Field(default=604800)
        ratio: float = Field(default=3.0)

    settings_example = {"interval": 604800, "ratio": 3.0}
    drift = check_settings_value_parity(M, settings_example, exceptions=frozenset())
    assert drift == []


def test_invariant5_respects_exceptions() -> None:
    """An intentional divergence in the exception set is skipped."""
    from pydantic import BaseModel, Field

    class M(BaseModel):
        interval: int = Field(default=604800)

    settings_example = {"interval": 0}
    drift = check_settings_value_parity(
        M, settings_example, exceptions=frozenset({"interval"})
    )
    assert drift == []


def test_invariant5_ignores_bool_fields() -> None:
    """Bool defaults are not value-parity checked (bool subclasses int)."""
    from pydantic import BaseModel, Field

    class M(BaseModel):
        enabled: bool = Field(default=True)

    # A JSON that disagrees on a bool must NOT fire invariant 5
    # (bool is a subclass of int; guard against false positives).
    settings_example = {"enabled": False}
    drift = check_settings_value_parity(M, settings_example, exceptions=frozenset())
    assert drift == []


def test_invariant5_detects_string_value_mismatch() -> None:
    """A str-defaulted field whose JSON value differs from its default fires."""
    from pydantic import BaseModel, Field

    class M(BaseModel):
        name: str = Field(default="mill")

    settings_example = {"name": "other"}
    drift = check_settings_value_parity(M, settings_example, exceptions=frozenset())
    assert len(drift) == 1
    assert "name" in drift[0]
    assert "other" in drift[0]


def test_invariant5_passes_when_string_values_match() -> None:
    """No drift when the JSON string equals the model str default."""
    from pydantic import BaseModel, Field

    class M(BaseModel):
        name: str = Field(default="mill")

    settings_example = {"name": "mill"}
    drift = check_settings_value_parity(M, settings_example, exceptions=frozenset())
    assert drift == []


def test_invariant5_detects_path_value_mismatch() -> None:
    """A Path-defaulted field whose JSON value differs fires via str() comparison."""
    from pathlib import Path

    from pydantic import BaseModel, Field

    class M(BaseModel):
        data_dir: Path = Field(default=Path(".data"))

    settings_example = {"data_dir": "/data"}
    drift = check_settings_value_parity(M, settings_example, exceptions=frozenset())
    assert len(drift) == 1
    assert "data_dir" in drift[0]


def test_invariant5_passes_when_path_values_match() -> None:
    """No drift when the JSON string equals str(Path default)."""
    from pathlib import Path

    from pydantic import BaseModel, Field

    class M(BaseModel):
        data_dir: Path = Field(default=Path(".data"))

    settings_example = {"data_dir": ".data"}
    drift = check_settings_value_parity(M, settings_example, exceptions=frozenset())
    assert drift == []


def test_invariant5_respects_string_path_exceptions() -> None:
    """A diverging string/Path field in the exception set is skipped."""
    from pathlib import Path

    from pydantic import BaseModel, Field

    class M(BaseModel):
        name: str = Field(default="mill")
        data_dir: Path = Field(default=Path(".data"))

    settings_example = {"name": "other", "data_dir": "/data"}
    drift = check_settings_value_parity(
        M, settings_example, exceptions=frozenset({"name", "data_dir"})
    )
    assert drift == []


def test_invariant5_skips_non_string_template_value_for_str_default() -> None:
    """A non-string JSON value next to a string/Path default is not comparable."""
    from pathlib import Path

    from pydantic import BaseModel, Field

    class M(BaseModel):
        name: str = Field(default="mill")
        data_dir: Path = Field(default=Path(".data"))

    settings_example = {"name": 42, "data_dir": ["/data"]}
    drift = check_settings_value_parity(M, settings_example, exceptions=frozenset())
    assert drift == []


def test_invariant5_ignores_fields_absent_from_example() -> None:
    """A field with no JSON key is invariant 2's concern, not invariant 5's."""
    from pydantic import BaseModel, Field

    class M(BaseModel):
        interval: int = Field(default=604800)

    drift = check_settings_value_parity(M, {}, exceptions=frozenset())
    assert drift == []


def test_invariant5_detects_list_value_mismatch() -> None:
    """A list-typed field whose JSON value differs from its default fires."""
    from pydantic import BaseModel, Field

    class M(BaseModel):
        patterns: list[str] = Field(default=["a", "b", "c"])

    settings_example = {"patterns": ["a", "b"]}
    drift = check_settings_value_parity(M, settings_example, exceptions=frozenset())
    assert len(drift) == 1
    assert "patterns" in drift[0]


def test_invariant5_passes_when_list_values_match() -> None:
    """No drift when the JSON list equals the model default element-wise."""
    from pydantic import BaseModel, Field

    class M(BaseModel):
        patterns: list[str] = Field(default=["a", "b", "c"])

    settings_example = {"patterns": ["a", "b", "c"]}
    drift = check_settings_value_parity(M, settings_example, exceptions=frozenset())
    assert drift == []


def test_invariant5_list_comparison_is_order_sensitive() -> None:
    """A reordered JSON list fires — list parity compares in order."""
    from pydantic import BaseModel, Field

    class M(BaseModel):
        patterns: list[str] = Field(default=["a", "b"])

    settings_example = {"patterns": ["b", "a"]}
    drift = check_settings_value_parity(M, settings_example, exceptions=frozenset())
    assert len(drift) == 1
    assert "patterns" in drift[0]


def test_invariant5_respects_list_exceptions() -> None:
    """An intentional list divergence in the exception set is skipped."""
    from pydantic import BaseModel, Field

    class M(BaseModel):
        patterns: list[str] = Field(default=["a", "b"])

    settings_example = {"patterns": ["a"]}
    drift = check_settings_value_parity(
        M, settings_example, exceptions=frozenset({"patterns"})
    )
    assert drift == []


def test_invariant5_ignores_empty_list_default() -> None:
    """An empty-list default is not a value-parity signal."""
    from pydantic import BaseModel, Field

    class M(BaseModel):
        patterns: list[str] = Field(default=[])

    settings_example = {"patterns": ["a", "b"]}
    drift = check_settings_value_parity(M, settings_example, exceptions=frozenset())
    assert drift == []


def test_invariant5_detects_tuple_value_mismatch() -> None:
    """A tuple-typed field whose JSON value differs from its default fires —
    the tuple arm generalizes the list arm of _comparable_default."""
    from pydantic import BaseModel, Field

    class M(BaseModel):
        tags: tuple[str, ...] = Field(default=("a", "b", "c"))

    settings_example = {"tags": ["a", "b"]}
    drift = check_settings_value_parity(M, settings_example, exceptions=frozenset())
    assert len(drift) == 1
    assert "tags" in drift[0]


def test_invariant5_passes_when_tuple_values_match() -> None:
    """No drift when the JSON list equals the model tuple default element-wise."""
    from pydantic import BaseModel, Field

    class M(BaseModel):
        tags: tuple[str, ...] = Field(default=("a", "b", "c"))

    settings_example = {"tags": ["a", "b", "c"]}
    drift = check_settings_value_parity(M, settings_example, exceptions=frozenset())
    assert drift == []


def test_invariant5_tuple_comparison_is_order_sensitive() -> None:
    """A reordered JSON list fires — a tuple default compares element-wise, in order."""
    from pydantic import BaseModel, Field

    class M(BaseModel):
        tags: tuple[str, ...] = Field(default=("a", "b"))

    settings_example = {"tags": ["b", "a"]}
    drift = check_settings_value_parity(M, settings_example, exceptions=frozenset())
    assert len(drift) == 1
    assert "tags" in drift[0]


def test_invariant5_respects_tuple_exceptions() -> None:
    """An intentional tuple divergence in the exception set is skipped."""
    from pydantic import BaseModel, Field

    class M(BaseModel):
        tags: tuple[str, ...] = Field(default=("a", "b"))

    settings_example = {"tags": ["a"]}
    drift = check_settings_value_parity(
        M, settings_example, exceptions=frozenset({"tags"})
    )
    assert drift == []


def test_invariant5_ignores_empty_tuple_default() -> None:
    """An empty-tuple default is not a value-parity signal."""
    from pydantic import BaseModel, Field

    class M(BaseModel):
        tags: tuple[str, ...] = Field(default=())

    settings_example = {"tags": ["a", "b"]}
    drift = check_settings_value_parity(M, settings_example, exceptions=frozenset())
    assert drift == []


def test_real_ingest_blocked_source_tags_tuple_parity() -> None:
    """The committed template's ingest_blocked_source_tags array equals the
    model tuple default element-wise — regression for the tuple/Sequence
    arm of invariant 5 (which previously returned None for any non-list,
    non-str default and never value-compared a tuple field)."""
    from robotsix_mill.config import Settings

    example = json.loads((_REPO_ROOT / "config" / "config.example.json").read_text())
    expected = Settings.model_fields["ingest_blocked_source_tags"].default
    assert example["settings"]["ingest_blocked_source_tags"] == list(expected)
    assert len(expected) == 6


def test_real_blocked_auto_resume_patterns_list_parity() -> None:
    """The committed template's blocked_auto_resume_patterns list equals the
    model default element-wise — regression for the 15-vs-12-entry drift
    (PR #3701) that the numeric-only invariant structurally skipped."""
    from robotsix_mill.config import Settings

    example = json.loads((_REPO_ROOT / "config" / "config.example.json").read_text())
    expected = Settings.model_fields["blocked_auto_resume_patterns"].default
    assert example["settings"]["blocked_auto_resume_patterns"] == expected
    assert len(expected) == 15


def test_real_string_path_divergences_are_excepted() -> None:
    """The committed template's string/Path divergences (data_dir,
    trace_review_target_repo_id) are documented in the value-parity allowlist —
    regression for the str/Path extension of invariant 5 (which the
    numeric-only gate previously skipped mechanically)."""
    from robotsix_mill.config import Settings
    from robotsix_mill.config._sync_allowlists import SETTINGS_VALUE_PARITY_EXCEPTIONS

    example = json.loads((_REPO_ROOT / "config" / "config.example.json").read_text())

    assert str(Settings.model_fields["data_dir"].default) == ".data"
    assert example["settings"]["data_dir"] == "/data"
    assert "data_dir" in SETTINGS_VALUE_PARITY_EXCEPTIONS

    assert Settings.model_fields["trace_review_target_repo_id"].default == ""
    assert example["settings"]["trace_review_target_repo_id"] == "robotsix-mill"
    assert "trace_review_target_repo_id" in SETTINGS_VALUE_PARITY_EXCEPTIONS


# ---------------------------------------------------------------------------
#  build_valid_settings_names — union of field names and aliases
# ---------------------------------------------------------------------------


def test_valid_names_include_field_names_and_aliases() -> None:
    from robotsix_mill.config import Settings

    names = build_valid_settings_names(Settings)
    # Field name with no alias.
    assert "claude_sdk_vision_enabled" in names
    # Alias-bearing field exposes both the name and the alias.
    # After the alias removal (Uppercase→lowercase rename), validation_alias
    # uses AliasChoices — both forms appear in valid names.
    assert "forge_kind" in names
