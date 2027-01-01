import logging
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.config import Settings
from app.services import embeddings


def _test_settings(api_key: str = "test-api-key") -> Settings:
    return Settings(
        supabase_url="",
        supabase_service_role_key="",
        frontend_origin="http://localhost:3000",
        gemini_api_key=api_key,
        gemini_model="gemini-test-model",
        ai_provider="ollama",
        ollama_base_url="http://localhost:11434",
        ollama_model="qwen2.5:0.5b",
    )


@pytest.mark.parametrize(
    ("method_name", "task_type"),
    [
        ("embed_document", "RETRIEVAL_DOCUMENT"),
        ("embed_query", "RETRIEVAL_QUERY"),
    ],
)
def test_embedding_uses_gemini_model_and_task_configuration(
    monkeypatch,
    method_name: str,
    task_type: str,
) -> None:
    expected_values = [0.25] * embeddings.EMBEDDING_DIMENSIONS
    gemini_client = Mock()
    gemini_client.models.embed_content.return_value = SimpleNamespace(
        embeddings=[SimpleNamespace(values=expected_values)]
    )
    client_factory = Mock(return_value=gemini_client)
    monkeypatch.setattr(embeddings, "get_settings", _test_settings)
    monkeypatch.setattr(embeddings.genai, "Client", client_factory)

    result = getattr(embeddings, method_name)("  A prediction context.  ")

    assert result == expected_values
    client_factory.assert_called_once_with(api_key="test-api-key")
    request = gemini_client.models.embed_content.call_args.kwargs
    assert request["model"] == "gemini-embedding-001"
    assert request["contents"] == "A prediction context."
    assert request["config"].task_type == task_type
    assert request["config"].output_dimensionality == 768
    gemini_client.close.assert_called_once()


@pytest.mark.parametrize("text", ["", " \t\n"])
def test_embedding_rejects_empty_text_without_calling_gemini(
    monkeypatch,
    text: str,
) -> None:
    client_factory = Mock()
    monkeypatch.setattr(embeddings.genai, "Client", client_factory)

    with pytest.raises(ValueError, match="must not be empty"):
        embeddings.embed_document(text)

    client_factory.assert_not_called()


def test_embedding_rejects_non_text_input() -> None:
    with pytest.raises(TypeError, match="must be text"):
        embeddings.embed_query(None)  # type: ignore[arg-type]


def test_embedding_requires_configured_gemini_key(monkeypatch) -> None:
    client_factory = Mock()
    monkeypatch.setattr(
        embeddings,
        "get_settings",
        lambda: _test_settings(api_key=""),
    )
    monkeypatch.setattr(embeddings.genai, "Client", client_factory)

    with pytest.raises(embeddings.EmbeddingGenerationError, match="not configured"):
        embeddings.embed_query("A prediction to retrieve context for.")

    client_factory.assert_not_called()


def test_gemini_api_errors_are_sanitized_and_client_is_closed(
    monkeypatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret_marker = "must-not-appear-in-output"
    gemini_client = Mock()
    gemini_client.models.embed_content.side_effect = RuntimeError(
        f"request failed with key {secret_marker}"
    )
    monkeypatch.setattr(embeddings, "get_settings", _test_settings)
    monkeypatch.setattr(
        embeddings.genai,
        "Client",
        Mock(return_value=gemini_client),
    )
    caplog.set_level(logging.WARNING, logger=embeddings.__name__)

    with pytest.raises(embeddings.EmbeddingGenerationError) as error:
        embeddings.embed_document("A source chunk.")

    assert secret_marker not in str(error.value)
    assert secret_marker not in caplog.text
    assert "RuntimeError" in caplog.text
    gemini_client.close.assert_called_once()


@pytest.mark.parametrize(
    "response",
    [
        SimpleNamespace(embeddings=[]),
        SimpleNamespace(embeddings=[SimpleNamespace(values=None)]),
        SimpleNamespace(
            embeddings=[
                SimpleNamespace(values=[0.25] * (embeddings.EMBEDDING_DIMENSIONS - 1))
            ]
        ),
        SimpleNamespace(
            embeddings=[
                SimpleNamespace(
                    values=[float("nan")] * embeddings.EMBEDDING_DIMENSIONS
                )
            ]
        ),
    ],
)
def test_invalid_embedding_responses_raise_service_error(
    monkeypatch,
    response: SimpleNamespace,
) -> None:
    gemini_client = Mock()
    gemini_client.models.embed_content.return_value = response
    monkeypatch.setattr(embeddings, "get_settings", _test_settings)
    monkeypatch.setattr(
        embeddings.genai,
        "Client",
        Mock(return_value=gemini_client),
    )

    with pytest.raises(
        embeddings.EmbeddingGenerationError,
        match="invalid embedding response",
    ):
        embeddings.embed_query("A prediction query.")

    gemini_client.close.assert_called_once()
