import pytest

from app import ai


def test_default_is_off(monkeypatch):
    monkeypatch.delenv("AI_PROVIDER", raising=False)
    assert ai.provider() == "none" and not ai.enabled()
    with pytest.raises(ai.AIDisabled):
        ai.complete("s", "p")


def test_bad_provider(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "skynet")
    with pytest.raises(ValueError):
        ai.provider()


def test_bedrock_maps_to_us_profile(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "bedrock")
    monkeypatch.delenv("AI_MODEL", raising=False)
    assert ai.model() == "us.anthropic.claude-sonnet-4-6"


def test_openai_requires_model(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "openai_compatible")
    monkeypatch.delenv("AI_MODEL", raising=False)
    with pytest.raises(ValueError):
        ai.complete("s", "p")
