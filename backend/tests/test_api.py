import logging
from datetime import date, datetime, timezone
from typing import Any
from unittest.mock import Mock

import httpx
import pytest
from fastapi.testclient import TestClient
from google.genai.errors import ServerError

from app.config import Settings
from app.database import get_supabase_client
from app.main import app
from app.services import ai_challenge
from app.services.predictions import SupabaseOperationError


class FakeResponse:
    def __init__(self, data: Any):
        self.data = data


class FakeQuery:
    def __init__(self, rows: list[dict[str, Any]]):
        self.rows = rows
        self.operation = "select"
        self.payload: dict[str, Any] = {}
        self.prediction_id: int | None = None
        self.columns = "*"
        self.sort_column: str | None = None
        self.sort_descending = False

    def select(self, columns: str) -> "FakeQuery":
        self.columns = columns
        return self

    def insert(self, payload: dict[str, Any]) -> "FakeQuery":
        self.operation = "insert"
        self.payload = payload
        return self

    def update(self, payload: dict[str, Any]) -> "FakeQuery":
        self.operation = "update"
        self.payload = payload
        return self

    def delete(self) -> "FakeQuery":
        self.operation = "delete"
        return self

    def eq(self, column: str, value: int) -> "FakeQuery":
        assert column == "id"
        self.prediction_id = value
        return self

    def order(self, column: str, desc: bool = False) -> "FakeQuery":
        self.sort_column = column
        self.sort_descending = desc
        return self

    def execute(self) -> FakeResponse:
        if self.operation == "insert":
            next_id = max((row["id"] for row in self.rows), default=0) + 1
            row = {
                **self.payload,
                "id": next_id,
                "outcome": "pending",
                "ai_challenge": None,
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
            self.rows.append(row)
            return FakeResponse([row])

        if self.operation == "update":
            matches = [row for row in self.rows if row["id"] == self.prediction_id]
            for row in matches:
                row.update(self.payload)
            return FakeResponse(matches)

        if self.operation == "delete":
            matches = [row for row in self.rows if row["id"] == self.prediction_id]
            self.rows[:] = [row for row in self.rows if row["id"] != self.prediction_id]
            return FakeResponse([{"id": row["id"]} for row in matches])

        selected_rows = self.rows
        if self.columns != "*":
            selected_columns = [column.strip() for column in self.columns.split(",")]
            selected_rows = [
                {column: row[column] for column in selected_columns}
                for row in self.rows
            ]
        if self.sort_column:
            selected_rows = sorted(
                selected_rows,
                key=lambda row: row[self.sort_column],
                reverse=self.sort_descending,
            )
        return FakeResponse(selected_rows)


class FakeSupabaseClient:
    def __init__(self, rows: list[dict[str, Any]] | None = None):
        self.rows = rows if rows is not None else []

    def table(self, table_name: str) -> FakeQuery:
        assert table_name == "predictions"
        return FakeQuery(self.rows)


@pytest.fixture
def fake_client() -> FakeSupabaseClient:
    return FakeSupabaseClient(
        [
            {
                "id": 1,
                "prediction": "A demo prediction",
                "confidence": 80,
                "check_date": date(2027, 1, 7).isoformat(),
                "outcome": "pending",
                "ai_challenge": None,
                "created_at": "2026-12-31T00:00:00+00:00",
                "game_title": "Dota 2",
            }
        ]
    )


@pytest.fixture(autouse=True)
def disable_real_gemini_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "app.routes.predictions.generate_ai_challenge",
        lambda prediction, game_title, confidence: None,
    )


@pytest.fixture
def client(fake_client: FakeSupabaseClient) -> TestClient:
    app.dependency_overrides[get_supabase_client] = lambda: fake_client
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def test_health(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.parametrize("confidence", [40, 101])
def test_create_rejects_confidence_out_of_range(
    client: TestClient,
    confidence: int,
) -> None:
    response = client.post(
        "/predictions",
        json={
            "prediction": "A test prediction",
            "confidence": confidence,
            "check_date": "2027-01-07",
            "game_title": "Dota 2",
        },
    )
    assert response.status_code == 422


@pytest.mark.parametrize(
    ("field", "value"),
    [("prediction", " \t "), ("game_title", "\n\t")],
)
def test_create_rejects_blank_text_fields(
    client: TestClient,
    field: str,
    value: str,
) -> None:
    payload = {
        "prediction": "A test prediction",
        "confidence": 70,
        "check_date": "2027-01-07",
        "game_title": "Valorant",
    }
    payload[field] = value

    response = client.post("/predictions", json=payload)
    assert response.status_code == 422


def test_create_and_list_predictions(client: TestClient) -> None:
    created = client.post(
        "/predictions",
        json={
            "prediction": "  Team demo will win  ",
            "confidence": 70,
            "check_date": "2027-01-07",
            "game_title": "  Valorant  ",
        },
    )
    assert created.status_code == 201
    assert created.json()["prediction"] == "Team demo will win"
    assert created.json()["game_title"] == "Valorant"
    assert created.json()["outcome"] == "pending"
    assert created.json()["ai_challenge"] is None

    listed = client.get("/predictions")
    assert listed.status_code == 200
    assert [row["created_at"] for row in listed.json()] == sorted(
        [row["created_at"] for row in listed.json()],
        reverse=True,
    )


def test_create_saves_ai_challenge_and_returns_updated_prediction(
    client: TestClient,
    fake_client: FakeSupabaseClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    challenge = "A draft adjustment could make the series closer than expected."
    generate_challenge = Mock(return_value=challenge)
    monkeypatch.setattr(
        "app.routes.predictions.generate_ai_challenge",
        generate_challenge,
    )

    response = client.post(
        "/predictions",
        json={
            "prediction": "Team Spirit will win its next Dota 2 series.",
            "confidence": 80,
            "check_date": "2027-01-07",
            "game_title": "Dota 2",
        },
    )

    assert response.status_code == 201
    assert response.json()["ai_challenge"] == challenge
    assert len(fake_client.rows) == 2
    assert fake_client.rows[-1]["ai_challenge"] == challenge
    generate_challenge.assert_called_once_with(
        prediction="Team Spirit will win its next Dota 2 series.",
        game_title="Dota 2",
        confidence=80,
    )


def test_gemini_failure_keeps_inserted_prediction(
    client: TestClient,
    fake_client: FakeSupabaseClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_generation(
        prediction: str,
        game_title: str,
        confidence: int,
    ) -> None:
        raise TimeoutError()

    monkeypatch.setattr("app.routes.predictions.generate_ai_challenge", fail_generation)

    response = client.post(
        "/predictions",
        json={
            "prediction": "Team Spirit will win its next Dota 2 series.",
            "confidence": 80,
            "check_date": "2027-01-07",
            "game_title": "Dota 2",
        },
    )

    assert response.status_code == 201
    assert response.json()["ai_challenge"] is None
    assert len(fake_client.rows) == 2


def test_insert_failure_does_not_call_gemini(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_insert(database_client: Any, prediction: Any) -> dict[str, Any]:
        raise SupabaseOperationError()

    generate_challenge = Mock(return_value="A challenge")
    monkeypatch.setattr("app.routes.predictions.create_prediction", fail_insert)
    monkeypatch.setattr(
        "app.routes.predictions.generate_ai_challenge",
        generate_challenge,
    )
    response = client.post(
        "/predictions",
        json={
            "prediction": "A test prediction",
            "confidence": 70,
            "check_date": "2027-01-07",
            "game_title": "Valorant",
        },
    )

    assert response.status_code == 502
    assert generate_challenge.call_count == 0


def test_missing_gemini_key_keeps_prediction_creation_working(
    client: TestClient,
    fake_client: FakeSupabaseClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(
        supabase_url="",
        supabase_service_role_key="",
        frontend_origin="http://localhost:3000",
        gemini_api_key="",
        gemini_model="gemini-3.5-flash-lite",
        ai_provider="api",
        ollama_base_url="http://localhost:11434",
        ollama_model="qwen2.5:0.5b",
    )
    gemini_client = Mock()
    monkeypatch.setattr(ai_challenge, "get_settings", lambda: settings)
    monkeypatch.setattr(ai_challenge.genai, "Client", gemini_client)
    monkeypatch.setattr(
        "app.routes.predictions.generate_ai_challenge",
        ai_challenge.generate_ai_challenge,
    )

    response = client.post(
        "/predictions",
        json={
            "prediction": "Team Spirit will win its next Dota 2 series.",
            "confidence": 80,
            "check_date": "2027-01-07",
            "game_title": "Dota 2",
        },
    )

    assert response.status_code == 201
    assert response.json()["ai_challenge"] is None
    assert len(fake_client.rows) == 2
    gemini_client.assert_not_called()


def test_ollama_unavailable_keeps_prediction_creation_working(
    client: TestClient,
    fake_client: FakeSupabaseClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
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
    ollama_request = Mock(side_effect=httpx.ConnectError("Ollama unavailable"))
    monkeypatch.setattr(ai_challenge, "get_settings", lambda: settings)
    monkeypatch.setattr(ai_challenge.httpx, "post", ollama_request)
    monkeypatch.setattr(
        "app.routes.predictions.generate_ai_challenge",
        ai_challenge.generate_ai_challenge,
    )

    response = client.post(
        "/predictions",
        json={
            "prediction": "Team Spirit will win its next Dota 2 series.",
            "confidence": 80,
            "check_date": "2027-01-07",
            "game_title": "Dota 2",
        },
    )

    assert response.status_code == 201
    assert response.json()["ai_challenge"] is None
    assert len(fake_client.rows) == 2
    ollama_request.assert_called_once()


def test_gemini_failure_does_not_leak_key_to_logs_or_response(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret = "test-only-gemini-secret"
    settings = Settings(
        supabase_url="",
        supabase_service_role_key="",
        frontend_origin="http://localhost:3000",
        gemini_api_key=secret,
        gemini_model="gemini-3.5-flash-lite",
        ai_provider="api",
        ollama_base_url="http://localhost:11434",
        ollama_model="qwen2.5:0.5b",
    )
    gemini_client = Mock()
    gemini_client.models.generate_content.side_effect = ServerError(
        504,
        {"message": f"Request failed for key {secret}"},
    )
    monkeypatch.setattr(ai_challenge, "get_settings", lambda: settings)
    monkeypatch.setattr(
        ai_challenge.genai,
        "Client",
        Mock(return_value=gemini_client),
    )
    monkeypatch.setattr(
        "app.routes.predictions.generate_ai_challenge",
        ai_challenge.generate_ai_challenge,
    )
    caplog.set_level(logging.WARNING)

    response = client.post(
        "/predictions",
        json={
            "prediction": "Team Spirit will win its next Dota 2 series.",
            "confidence": 80,
            "check_date": "2027-01-07",
            "game_title": "Dota 2",
        },
    )

    assert response.status_code == 201
    assert response.json()["ai_challenge"] is None
    assert secret not in caplog.text
    assert secret not in response.text


def test_update_and_delete_predictions(client: TestClient) -> None:
    updated = client.patch("/predictions/1", json={"outcome": "right"})
    assert updated.status_code == 200
    assert updated.json()["outcome"] == "right"

    deleted = client.delete("/predictions/1")
    assert deleted.status_code == 200
    assert deleted.json()["message"] == "Prediction 1 was deleted."

    missing_update = client.patch("/predictions/999", json={"outcome": "wrong"})
    missing_delete = client.delete("/predictions/999")
    assert missing_update.status_code == 404
    assert missing_delete.status_code == 404


def test_stats_only_uses_finished_predictions(client: TestClient) -> None:
    pending = client.post(
        "/predictions",
        json={
            "prediction": "Pending demo prediction",
            "confidence": 100,
            "check_date": "2027-01-07",
            "game_title": "Counter-Strike 2",
        },
    )
    wrong = client.post(
        "/predictions",
        json={
            "prediction": "Finished demo prediction",
            "confidence": 60,
            "check_date": "2027-01-07",
            "game_title": "Valorant",
        },
    )
    assert pending.status_code == 201
    assert wrong.status_code == 201

    right = client.patch("/predictions/1", json={"outcome": "right"})
    wrong_outcome = client.patch(
        f"/predictions/{wrong.json()['id']}",
        json={"outcome": "wrong"},
    )
    assert right.status_code == 200
    assert wrong_outcome.status_code == 200
    stats = client.get("/stats")
    assert stats.status_code == 200
    assert stats.json() == {
        "total": 3,
        "pending": 1,
        "right": 1,
        "wrong": 1,
        "accuracy": 50.0,
        "average_confidence": 70.0,
    }


def test_stats_without_finished_predictions_returns_zeroes() -> None:
    pending_prediction = {
        "id": 1,
        "prediction": "A pending demo prediction",
        "confidence": 95,
        "check_date": "2027-01-07",
        "outcome": "pending",
        "ai_challenge": None,
        "created_at": "2026-12-31T00:00:00+00:00",
        "game_title": "Dota 2",
    }
    app.dependency_overrides[get_supabase_client] = lambda: FakeSupabaseClient(
        [pending_prediction]
    )
    try:
        with TestClient(app) as empty_client:
            response = empty_client.get("/stats")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json() == {
        "total": 1,
        "pending": 1,
        "right": 0,
        "wrong": 0,
        "accuracy": 0.0,
        "average_confidence": 0.0,
    }
