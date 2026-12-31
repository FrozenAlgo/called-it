from types import SimpleNamespace
from unittest.mock import Mock

from app.config import Settings, get_settings
from app.services import ai_challenge


def test_settings_load_gemini_configuration(monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-test-model")
    monkeypatch.setenv("AI_PROVIDER", "api")

    settings = get_settings()

    assert settings.gemini_api_key == "test-key"
    assert settings.gemini_model == "gemini-test-model"
    assert settings.ai_provider == "api"


def test_settings_default_to_api_provider_and_gemini_flash(monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.delenv("AI_PROVIDER", raising=False)

    settings = get_settings()

    assert settings.gemini_api_key == ""
    assert settings.gemini_model == "gemini-3.5-flash-lite"
    assert settings.ai_provider == "api"


def test_gemini_generation_uses_official_sdk_and_prompt(monkeypatch) -> None:
    settings = Settings(
        supabase_url="",
        supabase_service_role_key="",
        frontend_origin="http://localhost:3000",
        gemini_api_key="test-key",
        gemini_model="gemini-test-model",
        ai_provider="api",
    )
    gemini_client = Mock()
    gemini_client.models.generate_content.return_value = SimpleNamespace(
        text="A draft adaptation could change the outcome."
    )
    client_factory = Mock(return_value=gemini_client)
    monkeypatch.setattr(ai_challenge, "get_settings", lambda: settings)
    monkeypatch.setattr(ai_challenge.genai, "Client", client_factory)

    result = ai_challenge.generate_ai_challenge(
        "Team Spirit will win its next series.",
        "Dota 2",
    )

    assert result == "A draft adaptation could change the outcome."
    client_factory.assert_called_once()
    assert client_factory.call_args.kwargs["api_key"] == "test-key"
    http_options = client_factory.call_args.kwargs["http_options"]
    assert http_options.timeout == ai_challenge.REQUEST_TIMEOUT_MS
    assert http_options.retry_options.attempts == 2
    assert http_options.retry_options.initial_delay == 0.5
    assert http_options.retry_options.max_delay == 0.5
    assert http_options.retry_options.jitter == 0.1
    assert http_options.retry_options.http_status_codes == [500, 502, 503, 504]
    generation = gemini_client.models.generate_content.call_args.kwargs
    assert generation["model"] == "gemini-test-model"
    assert generation["config"].max_output_tokens == 96
    assert "not a betting app" in generation["contents"]
    assert "Dota 2" in generation["contents"]
    assert "Team Spirit will win its next series." in generation["contents"]
    gemini_client.close.assert_called_once()


def test_unsupported_provider_skips_gemini(monkeypatch) -> None:
    settings = Settings(
        supabase_url="",
        supabase_service_role_key="",
        frontend_origin="http://localhost:3000",
        gemini_api_key="test-key",
        gemini_model="gemini-test-model",
        ai_provider="ollama",
    )
    client_factory = Mock()
    monkeypatch.setattr(ai_challenge, "get_settings", lambda: settings)
    monkeypatch.setattr(ai_challenge.genai, "Client", client_factory)

    result = ai_challenge.generate_ai_challenge("A test prediction.", "Valorant")

    assert result is None
    client_factory.assert_not_called()
