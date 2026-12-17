import time
from dataclasses import dataclass
from typing import Any, Callable

import requests


AIRTABLE_API_URL = "https://api.airtable.com/v0"
RATE_LIMIT_RETRY_DELAY_SECONDS = 30.0
OTHER_RETRY_DELAY_SECONDS = 1.0


class AirtableError(RuntimeError):
    """Raised when Airtable cannot complete a safe lookup or create operation."""


class _RetryableAirtableError(Exception):
    def __init__(self, reason: str, delay_seconds: float):
        self.reason = reason
        self.delay_seconds = delay_seconds


@dataclass(frozen=True)
class CreateResult:
    record_id: str
    skipped: bool


class AirtableClient:
    def __init__(
        self,
        base_id: str,
        token: str,
        *,
        session: Any | None = None,
        timeout: float = 10.0,
        sleep_fn: Callable[[float], None] = time.sleep,
        max_retries: int = 2,
    ) -> None:
        self.base_id = base_id
        self.token = token
        self.session = session or requests.Session()
        self.timeout = timeout
        self.sleep_fn = sleep_fn
        self.max_retries = max_retries

    @property
    def _table_url(self) -> str:
        return f"{AIRTABLE_API_URL}/{self.base_id}/Handoffs"

    @property
    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
        }

    @staticmethod
    def _formula_for_deal(deal_id: str) -> str:
        escaped_deal_id = deal_id.replace("'", "''")
        return f"{{hubspot_deal_id}}='{escaped_deal_id}'"

    def _request(self, method: str, **kwargs: Any) -> Any:
        try:
            response = self.session.request(
                method,
                timeout=self.timeout,
                headers=self._headers,
                **kwargs,
            )
        except requests.Timeout as exc:
            raise _RetryableAirtableError("timeout", OTHER_RETRY_DELAY_SECONDS) from exc
        except requests.RequestException as exc:
            raise AirtableError("Airtable request failed") from exc

        if response.status_code == 429 or response.status_code >= 500:
            delay = (
                RATE_LIMIT_RETRY_DELAY_SECONDS
                if response.status_code == 429
                else OTHER_RETRY_DELAY_SECONDS
            )
            raise _RetryableAirtableError(f"HTTP {response.status_code}", delay)
        if response.status_code < 200 or response.status_code >= 300:
            error_type, message = self._error_details(response)
            raise AirtableError(
                f"Airtable request failed with HTTP {response.status_code}: "
                f"{error_type}: {message}"
            )
        return response

    def _error_details(self, response: Any) -> tuple[str, str]:
        try:
            payload = response.json()
        except (ValueError, TypeError):
            return "unknown", "Airtable returned no readable error message"

        error = payload.get("error") if isinstance(payload, dict) else None
        if isinstance(error, dict):
            error_type = error.get("type", "unknown")
            message = error.get("message", "Airtable returned no error message")
        else:
            error_type = "unknown"
            message = "Airtable returned no structured error"

        safe_type = str(error_type).replace(self.token, "[redacted]")
        safe_message = str(message).replace(self.token, "[redacted]")
        return safe_type, safe_message

    @staticmethod
    def _response_json(response: Any) -> dict[str, Any]:
        try:
            payload = response.json()
        except (ValueError, TypeError) as exc:
            raise AirtableError("Airtable returned invalid JSON") from exc
        if not isinstance(payload, dict):
            raise AirtableError("Airtable returned an invalid response")
        return payload

    def _find_existing_once(self, hubspot_deal_id: str) -> str | None:
        response = self._request(
            "GET",
            url=self._table_url,
            params={"filterByFormula": self._formula_for_deal(hubspot_deal_id)},
        )
        payload = self._response_json(response)
        records = payload.get("records")
        if not isinstance(records, list):
            raise AirtableError("Airtable response is missing records")
        if not records:
            return None
        first_record = records[0]
        if not isinstance(first_record, dict) or not isinstance(first_record.get("id"), str):
            raise AirtableError("Airtable response contains an invalid record")
        return first_record["id"]

    def find_existing_record(self, hubspot_deal_id: str) -> str | None:
        """Return the first Airtable record ID for a deal, or None."""
        for retry_number in range(self.max_retries + 1):
            try:
                return self._find_existing_once(hubspot_deal_id)
            except _RetryableAirtableError as exc:
                if retry_number >= self.max_retries:
                    raise AirtableError(
                        f"Airtable lookup failed after {self.max_retries} retries ({exc.reason})"
                    ) from exc
                self.sleep_fn(exc.delay_seconds)
        raise AssertionError("unreachable")

    def _create_once(self, fields: dict[str, Any]) -> str:
        response = self._request(
            "POST",
            url=self._table_url,
            json={"fields": fields},
        )
        payload = self._response_json(response)
        record_id = payload.get("id")
        if not isinstance(record_id, str):
            raise AirtableError("Airtable response is missing the created record ID")
        return record_id

    def create_record(self, fields: dict[str, Any]) -> CreateResult:
        """Create one record, skipping it when the deal already exists."""
        hubspot_deal_id = fields.get("hubspot_deal_id")
        if not isinstance(hubspot_deal_id, str):
            raise AirtableError("hubspot_deal_id is required to create an Airtable record")

        existing_record_id = self.find_existing_record(hubspot_deal_id)
        if existing_record_id is not None:
            return CreateResult(record_id=existing_record_id, skipped=True)

        for retry_number in range(self.max_retries + 1):
            try:
                record_id = self._create_once(fields)
                return CreateResult(record_id=record_id, skipped=False)
            except _RetryableAirtableError as exc:
                if retry_number >= self.max_retries:
                    raise AirtableError(
                        f"Airtable create failed after {self.max_retries} retries ({exc.reason})"
                    ) from exc

                self.sleep_fn(exc.delay_seconds)
                existing_record_id = self.find_existing_record(hubspot_deal_id)
                if existing_record_id is not None:
                    return CreateResult(record_id=existing_record_id, skipped=True)

        raise AssertionError("unreachable")
