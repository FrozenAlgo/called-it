from datetime import date, datetime, timezone
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.database import get_supabase_client
from app.main import app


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
