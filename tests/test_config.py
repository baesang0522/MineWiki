from pathlib import Path

import pytest
from pydantic import ValidationError

from paper_review.config import AppSettings, SettingsError, load_settings


def test_loads_default_settings() -> None:
    settings = load_settings(Path("config/settings.yaml"))
    assert settings.default_limit == 7
    assert settings.default_window_weeks == 4
    assert settings.source_quotas.model_dump() == {
        "huggingface": 5,
        "google_research": 1,
        "google_deepmind": 1,
    }


def test_rejects_parent_traversal(tmp_path: Path) -> None:
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text("paths:\n  reports: ../outside\n", encoding="utf-8")

    with pytest.raises(SettingsError):
        load_settings(settings_path)


def test_quota_sum_below_limit_is_allowed_but_above_limit_is_invalid() -> None:
    settings = AppSettings.model_validate(
        {
            "default_limit": 6,
            "source_quotas": {
                "huggingface": 3,
                "google_research": 1,
                "google_deepmind": 1,
            },
        }
    )
    assert sum(settings.source_quotas.as_dict().values()) == 5

    with pytest.raises(ValidationError):
        AppSettings.model_validate({"source_quotas": {"huggingface": -1}})
    with pytest.raises(ValidationError):
        AppSettings.model_validate({"default_limit": 2, "source_quotas": {"huggingface": 3}})
