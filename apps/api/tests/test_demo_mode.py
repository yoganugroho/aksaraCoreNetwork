"""Demo mode settings (docs/design/demo-mode.md §5.1; tasks/demo-mode DM1):
off by default, and startup refuses it next to anything that reaches the
outside world."""

import logging

import pytest
from pydantic import ValidationError

from app.core.config import Settings


def _settings(**values):
    base = {
        "_env_file": None,
        "database_url": "postgresql+asyncpg://x/y",
        "debug": True,
    }
    return Settings(**{**base, **values})


def test_off_by_default():
    s = _settings()
    assert (s.feature_demo_mode, s.demo_auto_reset) == (False, False)


def test_demo_mode_starts_with_a_warning(caplog):
    with caplog.at_level(logging.WARNING, logger="app.core.config"):
        s = _settings(feature_demo_mode=True, demo_auto_reset=True)
    assert s.feature_demo_mode and s.demo_auto_reset
    assert "FEATURE_DEMO_MODE is on" in caplog.text


@pytest.mark.parametrize(
    ("values", "named"),
    [
        ({"crossref_base_url": "https://doi.crossref.org"}, "CROSSREF_BASE_URL"),
        ({"crossref_base_url": "https://doi.crossref.org/"}, "CROSSREF_BASE_URL"),
        ({"feature_doi_registration": True}, "FEATURE_DOI_REGISTRATION"),
        ({"feature_orcid_auth": True}, "FEATURE_ORCID_AUTH"),
    ],
)
def test_demo_mode_refuses_outside_effects(values, named):
    with pytest.raises(ValidationError, match=named):
        _settings(feature_demo_mode=True, **values)


def test_the_same_settings_are_fine_without_demo_mode():
    s = _settings(
        crossref_base_url="https://doi.crossref.org",
        feature_doi_registration=True,
        feature_reviewer_pool=True,
        feature_orcid_auth=True,
    )
    assert s.feature_demo_mode is False


def test_the_test_crossref_is_fine_in_demo_mode():
    s = _settings(feature_demo_mode=True)
    assert s.crossref_base_url == "https://test.crossref.org"


def test_the_reviewer_pool_is_allowed_in_demo_mode():
    """Its ARN connection comes from DEMO_ARN_* and visitors can't change it
    (test_demo_guards)."""
    s = _settings(feature_demo_mode=True, feature_reviewer_pool=True)
    assert s.feature_demo_mode and s.feature_reviewer_pool
