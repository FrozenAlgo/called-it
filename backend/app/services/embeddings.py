import logging
import math
from typing import Literal

from google import genai
from google.genai import types

from app.config import get_settings


logger = logging.getLogger(__name__)
EMBEDDING_MODEL = "gemini-embedding-001"
EMBEDDING_DIMENSIONS = 768
EmbeddingTaskType = Literal["RETRIEVAL_DOCUMENT", "RETRIEVAL_QUERY"]


class EmbeddingGenerationError(Exception):
    """Raised when Gemini cannot return a valid text embedding."""


def embed_document(text: str) -> list[float]:
    return _generate_embedding(text, "RETRIEVAL_DOCUMENT")


def embed_query(text: str) -> list[float]:
    return _generate_embedding(text, "RETRIEVAL_QUERY")


def _generate_embedding(text: str, task_type: EmbeddingTaskType) -> list[float]:
    if not isinstance(text, str):
        raise TypeError("Embedding input must be text.")

    normalized_text = text.strip()
    if not normalized_text:
        raise ValueError("Embedding input must not be empty.")

    api_key = get_settings().gemini_api_key
    if not api_key:
        raise EmbeddingGenerationError(
            "Gemini embedding is unavailable: GEMINI_API_KEY is not configured."
        )

    try:
        client = genai.Client(api_key=api_key)
        try:
            response = client.models.embed_content(
                model=EMBEDDING_MODEL,
                contents=normalized_text,
                config=types.EmbedContentConfig(
                    task_type=task_type,
                    output_dimensionality=EMBEDDING_DIMENSIONS,
                ),
            )
        finally:
            client.close()
    except Exception as error:
        logger.warning(
            "Gemini embedding generation failed (%s).",
            type(error).__name__,
        )
        raise EmbeddingGenerationError(
            "Gemini embedding generation failed."
        ) from None

    embeddings = getattr(response, "embeddings", None)
    if not isinstance(embeddings, list) or len(embeddings) != 1:
        raise EmbeddingGenerationError(
            "Gemini returned an invalid embedding response."
        )

    values = getattr(embeddings[0], "values", None)
    if (
        not isinstance(values, list)
        or len(values) != EMBEDDING_DIMENSIONS
        or any(
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            for value in values
        )
    ):
        raise EmbeddingGenerationError(
            "Gemini returned an invalid embedding response."
        )

    return [float(value) for value in values]
