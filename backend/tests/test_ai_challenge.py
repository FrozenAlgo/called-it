from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from app.config import Settings, get_settings
from app.services import ai_challenge


RANKING_PREDICTION = "I'm a top 1% player of CS2 and I will win this year."
GAME_AGNOSTIC_SCENARIOS = [
    (RANKING_PREDICTION, "Counter-Strike 2", 82),
    ("I will win with 84% confidence.", "Arena Strike", 62),
    (
        "Team Aurora will win the international tournament this year.",
        "Arena Strike",
        77,
    ),
    ("Mira will qualify for the final.", "Nebula Racer", 73),
    ("Team Nova will win the next event.", "Unfamiliar Game X", 69),
    ("They will win.", "Unspecified game", 55),
    (
        "Team Nova will win because it has won every event this year.",
        "Unknown game",
        91,
    ),
]


def test_settings_load_ai_provider_configuration(monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-test-model")
    monkeypatch.setenv("AI_PROVIDER", "api")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://localhost:11434/")
    monkeypatch.setenv("OLLAMA_MODEL", "qwen-test:0.5b")

    settings = get_settings()

    assert settings.gemini_api_key == "test-key"
    assert settings.gemini_model == "gemini-test-model"
    assert settings.ai_provider == "api"
    assert settings.ollama_base_url == "http://localhost:11434"
    assert settings.ollama_model == "qwen-test:0.5b"


def test_settings_defaults_for_ai_providers(monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.delenv("AI_PROVIDER", raising=False)
    monkeypatch.delenv("OLLAMA_BASE_URL", raising=False)
    monkeypatch.delenv("OLLAMA_MODEL", raising=False)

    settings = get_settings()

    assert settings.gemini_api_key == ""
    assert settings.gemini_model == "gemini-3.5-flash-lite"
    assert settings.ai_provider == "api"
    assert settings.ollama_base_url == "http://localhost:11434"
    assert settings.ollama_model == "qwen2.5:0.5b"


def test_gemini_generation_uses_official_sdk_and_prompt(monkeypatch) -> None:
    settings = Settings(
        supabase_url="",
        supabase_service_role_key="",
        frontend_origin="http://localhost:3000",
        gemini_api_key="test-key",
        gemini_model="gemini-test-model",
        ai_provider="api",
        ollama_base_url="http://localhost:11434",
        ollama_model="qwen2.5:0.5b",
    )
    gemini_client = Mock()
    gemini_client.models.generate_content.return_value = SimpleNamespace(
        text="A draft adaptation could change the outcome."
    )
    client_factory = Mock(return_value=gemini_client)
    monkeypatch.setattr(ai_challenge, "get_settings", lambda: settings)
    monkeypatch.setattr(ai_challenge.genai, "Client", client_factory)
    ollama_request = Mock()
    monkeypatch.setattr(ai_challenge.httpx, "post", ollama_request)

    result = ai_challenge.generate_ai_challenge(
        RANKING_PREDICTION,
        "Counter-Strike 2",
        confidence=82,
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
    assert "Counter-Strike 2" in generation["contents"]
    assert "User-declared confidence: 82%" in generation["contents"]
    assert RANKING_PREDICTION in generation["contents"]
    assert "never a probability of winning" in generation["contents"]
    assert "not an objective probability or evidence for or against" in generation["contents"]
    assert "not an objective probability" in generation["contents"]
    ollama_request.assert_not_called()
    gemini_client.close.assert_called_once()


def test_ollama_generation_uses_chat_api_and_prompt(monkeypatch) -> None:
    settings = Settings(
        supabase_url="",
        supabase_service_role_key="",
        frontend_origin="http://localhost:3000",
        gemini_api_key="",
        gemini_model="gemini-3.5-flash-lite",
        ai_provider="ollama",
        ollama_base_url="http://localhost:11434/",
        ollama_model="qwen2.5:0.5b",
    )
    ollama_response = Mock()
    ollama_response.json.return_value = {
        "message": {"content": "  A draft adjustment could change the outcome.  "}
    }
    ollama_request = Mock(return_value=ollama_response)
    gemini_client = Mock()
    monkeypatch.setattr(ai_challenge, "get_settings", lambda: settings)
    monkeypatch.setattr(ai_challenge.httpx, "post", ollama_request)
    monkeypatch.setattr(ai_challenge.genai, "Client", gemini_client)

    result = ai_challenge.generate_ai_challenge(
        RANKING_PREDICTION,
        "Counter-Strike 2",
        confidence=82,
    )

    assert result == "A draft adjustment could change the outcome."
    ollama_request.assert_called_once_with(
        "http://localhost:11434/api/chat",
        json={
            "model": "qwen2.5:0.5b",
            "messages": [
                {"role": "system", "content": ai_challenge.CHALLENGE_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": (
                        "Game title: Counter-Strike 2\n"
                        "User-declared confidence: 82%\n"
                        f"Prediction text: {RANKING_PREDICTION}"
                    ),
                },
            ],
            "stream": False,
        },
        timeout=ai_challenge.OLLAMA_REQUEST_TIMEOUT_SECONDS,
    )
    ollama_response.raise_for_status.assert_called_once()
    gemini_client.assert_not_called()


@pytest.mark.parametrize("provider", ["api", "ollama"])
@pytest.mark.parametrize(
    ("prediction", "game_title", "confidence"),
    GAME_AGNOSTIC_SCENARIOS,
)
def test_shared_prompt_handles_general_prediction_context(
    monkeypatch,
    provider: str,
    prediction: str,
    game_title: str,
    confidence: int,
) -> None:
    settings = Settings(
        supabase_url="",
        supabase_service_role_key="",
        frontend_origin="http://localhost:3000",
        gemini_api_key="test-key" if provider == "api" else "",
        gemini_model="gemini-test-model",
        ai_provider=provider,
        ollama_base_url="http://localhost:11434",
        ollama_model="qwen2.5:0.5b",
    )
    challenge = "Which assumption is best supported by the supplied evidence?"
    gemini_client = Mock()
    gemini_client.models.generate_content.return_value = SimpleNamespace(text=challenge)
    client_factory = Mock(return_value=gemini_client)
    ollama_response = Mock()
    ollama_response.json.return_value = {"message": {"content": challenge}}
    ollama_request = Mock(return_value=ollama_response)
    monkeypatch.setattr(ai_challenge, "get_settings", lambda: settings)
    monkeypatch.setattr(ai_challenge.genai, "Client", client_factory)
    monkeypatch.setattr(ai_challenge.httpx, "post", ollama_request)

    result = ai_challenge.generate_ai_challenge(
        prediction,
        game_title,
        confidence=confidence,
    )

    assert result == challenge
    if provider == "api":
        generation = gemini_client.models.generate_content.call_args.kwargs
        prompt = generation["contents"]
        assert prompt.startswith(f"{ai_challenge.CHALLENGE_SYSTEM_PROMPT}\n\n")
        context = prompt.removeprefix(
            f"{ai_challenge.CHALLENGE_SYSTEM_PROMPT}\n\n"
        )
        ollama_request.assert_not_called()
    else:
        messages = ollama_request.call_args.kwargs["json"]["messages"]
        assert messages[0] == {
            "role": "system",
            "content": ai_challenge.CHALLENGE_SYSTEM_PROMPT,
        }
        context = messages[1]["content"]
        gemini_client.models.generate_content.assert_not_called()

    assert context == (
        f"Game title: {game_title}\n"
        f"User-declared confidence: {confidence}%\n"
        f"Prediction text: {prediction}"
    )
    system_prompt = ai_challenge.CHALLENGE_SYSTEM_PROMPT
    assert "not an objective probability" in system_prompt
    assert "evidence for or against the prediction" in system_prompt
    assert "high or low" in system_prompt
    assert "unverified claims" in system_prompt
    assert "challenge the uncertainty rather than inventing an explanation" in system_prompt
    assert "at most 35 words" in system_prompt


@pytest.mark.parametrize(
    "error",
    [
        httpx.ConnectError("Ollama unavailable"),
        httpx.TimeoutException("Ollama timed out"),
    ],
)
def test_ollama_unavailable_or_timeout_returns_none(monkeypatch, error) -> None:
    settings = Settings(
        supabase_url="",
        supabase_service_role_key="",
        frontend_origin="http://localhost:3000",
        gemini_api_key="",
        gemini_model="gemini-3.5-flash-lite",
        ai_provider="ollama",
        ollama_base_url="http://localhost:11434",
        ollama_model="qwen2.5:0.5b",
    )
    ollama_request = Mock(side_effect=error)
    gemini_client = Mock()
    monkeypatch.setattr(ai_challenge, "get_settings", lambda: settings)
    monkeypatch.setattr(ai_challenge.httpx, "post", ollama_request)
    monkeypatch.setattr(ai_challenge.genai, "Client", gemini_client)

    result = ai_challenge.generate_ai_challenge(
        "A test prediction.",
        "Valorant",
        confidence=70,
    )

    assert result is None
    ollama_request.assert_called_once()
    gemini_client.assert_not_called()


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {},
        {"message": []},
        {"message": {"content": ""}},
        {"message": {"content": " \t "}},
        {"message": {"content": 123}},
    ],
)
def test_ollama_empty_or_malformed_response_returns_none(monkeypatch, payload) -> None:
    settings = Settings(
        supabase_url="",
        supabase_service_role_key="",
        frontend_origin="http://localhost:3000",
        gemini_api_key="",
        gemini_model="gemini-3.5-flash-lite",
        ai_provider="ollama",
        ollama_base_url="http://localhost:11434",
        ollama_model="qwen2.5:0.5b",
    )
    ollama_response = Mock()
    ollama_response.json.return_value = payload
    monkeypatch.setattr(ai_challenge, "get_settings", lambda: settings)
    monkeypatch.setattr(ai_challenge.httpx, "post", Mock(return_value=ollama_response))

    result = ai_challenge.generate_ai_challenge(
        "A test prediction.",
        "Valorant",
        confidence=70,
    )

    assert result is None
    ollama_response.raise_for_status.assert_called_once()


def test_unsupported_provider_skips_both_clients(monkeypatch) -> None:
    settings = Settings(
        supabase_url="",
        supabase_service_role_key="",
        frontend_origin="http://localhost:3000",
        gemini_api_key="test-key",
        gemini_model="gemini-test-model",
        ai_provider="unsupported",
        ollama_base_url="http://localhost:11434",
        ollama_model="qwen2.5:0.5b",
    )
    client_factory = Mock()
    ollama_request = Mock()
    monkeypatch.setattr(ai_challenge, "get_settings", lambda: settings)
    monkeypatch.setattr(ai_challenge.genai, "Client", client_factory)
    monkeypatch.setattr(ai_challenge.httpx, "post", ollama_request)

    result = ai_challenge.generate_ai_challenge(
        "A test prediction.",
        "Valorant",
        confidence=70,
    )

    assert result is None
    client_factory.assert_not_called()
    ollama_request.assert_not_called()
