from dataclasses import dataclass

import pytest
import requests

from src.airtable_client import AirtableClient, AirtableError


DEAL_ID = "9000000001"
FIELDS = {"hubspot_deal_id": DEAL_ID, "client_name": "Casa Lumbre"}


@dataclass
class FakeResponse:
    status_code: int
    payload: dict

    def json(self) -> dict:
        return self.payload


class FakeSession:
    def __init__(self, outcomes: list[object]) -> None:
        self.outcomes = outcomes
        self.calls: list[dict] = []

    def request(self, method: str, **kwargs: object) -> FakeResponse:
        self.calls.append({"method": method, **kwargs})
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


def client(session: FakeSession, sleeps: list[float] | None = None) -> AirtableClient:
    return AirtableClient(
        "app-test",
        "token-that-must-not-appear-in-errors",
        session=session,
        timeout=3.5,
        sleep_fn=(sleeps if sleeps is not None else []).append,
    )


def test_find_existing_record_returns_record_id_and_uses_timeout() -> None:
    session = FakeSession([FakeResponse(200, {"records": [{"id": "rec_existing"}]})])

    record_id = client(session).find_existing_record(DEAL_ID)

    assert record_id == "rec_existing"
    assert session.calls[0]["method"] == "GET"
    assert session.calls[0]["timeout"] == 3.5
    assert session.calls[0]["params"]["filterByFormula"] == "{hubspot_deal_id}='9000000001'"


def test_create_record_posts_fields_when_deal_does_not_exist() -> None:
    session = FakeSession([
        FakeResponse(200, {"records": []}),
        FakeResponse(200, {"id": "rec_created"}),
    ])

    result = client(session).create_record(FIELDS)

    assert result.record_id == "rec_created"
    assert result.skipped is False
    assert [call["method"] for call in session.calls] == ["GET", "POST"]
    assert session.calls[1]["json"] == {"fields": FIELDS}
    assert all(call["timeout"] == 3.5 for call in session.calls)


def test_existing_deal_is_skipped_without_posting() -> None:
    session = FakeSession([FakeResponse(200, {"records": [{"id": "rec_existing"}]})])

    result = client(session).create_record(FIELDS)

    assert result.record_id == "rec_existing"
    assert result.skipped is True
    assert [call["method"] for call in session.calls] == ["GET"]


def test_retryable_create_failure_checks_for_duplicate_before_retry() -> None:
    sleeps: list[float] = []
    session = FakeSession([
        FakeResponse(200, {"records": []}),
        FakeResponse(500, {}),
        FakeResponse(200, {"records": []}),
        FakeResponse(200, {"id": "rec_created"}),
    ])

    result = client(session, sleeps).create_record(FIELDS)

    assert result.record_id == "rec_created"
    assert result.skipped is False
    assert [call["method"] for call in session.calls] == ["GET", "POST", "GET", "POST"]
    assert sleeps == [1.0]


def test_retryable_create_failure_returns_record_found_before_retry() -> None:
    sleeps: list[float] = []
    session = FakeSession([
        FakeResponse(200, {"records": []}),
        FakeResponse(429, {}),
        FakeResponse(200, {"records": [{"id": "rec_saved_after_timeout"}]}),
    ])

    result = client(session, sleeps).create_record(FIELDS)

    assert result.record_id == "rec_saved_after_timeout"
    assert result.skipped is True
    assert [call["method"] for call in session.calls] == ["GET", "POST", "GET"]
    assert sleeps == [30.0]


@pytest.mark.parametrize("failure", [requests.Timeout(), FakeResponse(503, {})])
def test_retryable_failures_are_retried_twice_without_real_wait(failure: object) -> None:
    sleeps: list[float] = []
    session = FakeSession([
        FakeResponse(200, {"records": []}),
        failure,
        FakeResponse(200, {"records": []}),
        failure,
        FakeResponse(200, {"records": []}),
        failure,
    ])

    with pytest.raises(AirtableError, match="after 2 retries"):
        client(session, sleeps).create_record(FIELDS)

    assert [call["method"] for call in session.calls] == ["GET", "POST", "GET", "POST", "GET", "POST"]
    assert sleeps == [1.0, 1.0]


def test_non_retryable_failure_stops_without_retry() -> None:
    session = FakeSession([
        FakeResponse(200, {"records": []}),
        FakeResponse(401, {"error": {"type": "AUTHENTICATION_REQUIRED", "message": "Invalid token"}}),
    ])

    with pytest.raises(AirtableError, match="HTTP 401: AUTHENTICATION_REQUIRED: Invalid token"):
        client(session).create_record(FIELDS)

    assert [call["method"] for call in session.calls] == ["GET", "POST"]


def test_non_retryable_error_includes_type_and_message_without_token() -> None:
    secret = "token-that-must-not-appear-in-errors"
    session = FakeSession([
        FakeResponse(401, {
            "error": {
                "type": "AUTHENTICATION_REQUIRED",
                "message": f"The credential {secret} is invalid",
            }
        })
    ])

    with pytest.raises(AirtableError) as raised:
        client(session).find_existing_record(DEAL_ID)

    message = str(raised.value)
    assert "AUTHENTICATION_REQUIRED" in message
    assert "The credential" in message
    assert secret not in message


def test_timeout_failure_does_not_expose_token() -> None:
    secret = "token-that-must-not-appear-in-errors"
    session = FakeSession([requests.Timeout(), requests.Timeout(), requests.Timeout()])

    with pytest.raises(AirtableError) as raised:
        client(session).find_existing_record(DEAL_ID)

    assert secret not in str(raised.value)
    assert "timeout" in str(raised.value)
