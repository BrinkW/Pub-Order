from __future__ import annotations

import pytest

from app.config import Settings, get_settings


def test_reads_and_trims_environment(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "  https://example.supabase.co \n")
    monkeypatch.setenv("SUPABASE_KEY", " anon-key ")

    settings = get_settings()

    assert settings.supabase_url == "https://example.supabase.co"
    assert settings.supabase_key == "anon-key"
    assert settings.supabase_configured


def test_missing_environment_is_not_configured(monkeypatch):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_KEY", raising=False)

    settings = get_settings()

    assert settings.supabase_url == ""
    assert settings.supabase_key == ""
    assert not settings.supabase_configured


@pytest.mark.parametrize(
    ("url", "key"),
    [
        ("", "anon-key"),
        ("https://example.supabase.co", ""),
        ("", ""),
    ],
)
def test_blank_value_is_not_configured(url, key):
    assert not Settings(url, key).supabase_configured


def test_public_url_defaults_to_the_supabase_url(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.delenv("SUPABASE_PUBLIC_URL", raising=False)
    assert get_settings().browser_supabase_url == "https://example.supabase.co"


def test_public_url_overrides_the_browser_url(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "http://gateway")
    monkeypatch.setenv("SUPABASE_PUBLIC_URL", " http://localhost:8000 ")
    settings = get_settings()
    assert settings.supabase_url == "http://gateway"
    assert settings.browser_supabase_url == "http://localhost:8000"
