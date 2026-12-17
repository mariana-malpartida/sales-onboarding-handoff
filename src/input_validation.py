import json
import re
from datetime import date
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictStr, ValidationError, field_validator

from .config import INTEGRATED_POS_SYSTEMS


DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class InputValidationError(ValueError):
    """Raised when the input contains one or more contract violations."""

    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("Input validation failed:\n" + "\n".join(f"- {error}" for error in errors))


class HandoffInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hubspot_deal_id: StrictStr
    client_name: StrictStr
    sales_rep: StrictStr
    call_date: StrictStr
    pos_system: StrictStr
    integration_token_received: StrictBool
    bank_fuc_received: StrictBool
    hardware_ready_to_ship: StrictBool
    tpvs: list[StrictStr] = Field(min_length=1)
    cash_closing_tpvs: list[StrictStr]
    call_notes: StrictStr
    estimated_go_live: StrictStr | None = None

    @field_validator("hubspot_deal_id")
    @classmethod
    def validate_deal_id(cls, value: str) -> str:
        if not re.fullmatch(r"[0-9]+", value):
            raise ValueError("must contain only digits 0-9")
        return value

    @field_validator("client_name", "sales_rep")
    @classmethod
    def validate_non_empty_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be empty")
        return value

    @field_validator("call_date", "estimated_go_live")
    @classmethod
    def validate_date_format(cls, value: str | None) -> str | None:
        if value is None:
            return value
        if not DATE_PATTERN.fullmatch(value):
            raise ValueError("must use YYYY-MM-DD")
        try:
            date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError("must be a valid calendar date in YYYY-MM-DD format") from exc
        return value

    @field_validator("pos_system")
    @classmethod
    def validate_pos_system(cls, value: str) -> str:
        if value not in INTEGRATED_POS_SYSTEMS:
            allowed = ", ".join(INTEGRATED_POS_SYSTEMS)
            raise ValueError(f"must be one of the integrated POS systems: {allowed}")
        return value

    @field_validator("tpvs", "cash_closing_tpvs")
    @classmethod
    def validate_tpv_list(cls, value: list[str]) -> list[str]:
        if any(not tpv.strip() for tpv in value):
            raise ValueError("must not contain blank TPV names")
        if len(value) != len(set(value)):
            raise ValueError("must not contain repeated TPVs")
        return value

    @field_validator("call_notes")
    @classmethod
    def validate_call_notes(cls, value: str) -> str:
        if len(value.strip()) < 30:
            raise ValueError("must contain at least 30 characters after trimming leading and trailing spaces")
        return value


def _format_pydantic_error(error: dict[str, Any]) -> str:
    location = ".".join(str(part) for part in error["loc"])
    message = error["msg"]
    if message.startswith("Value error, "):
        message = message.removeprefix("Value error, ")
    return f"{location}: {message}"


def validate_input(data: Any) -> HandoffInput:
    """Validate one decoded JSON object against the input contract."""
    errors: list[str] = []
    try:
        handoff = HandoffInput.model_validate(data)
    except ValidationError as exc:
        errors.extend(_format_pydantic_error(error) for error in exc.errors())
        handoff = None

    if isinstance(data, dict):
        raw_tpvs = data.get("tpvs")
        raw_cash_closing_tpvs = data.get("cash_closing_tpvs")
        if (
            isinstance(raw_tpvs, list)
            and isinstance(raw_cash_closing_tpvs, list)
            and all(isinstance(tpv, str) for tpv in raw_tpvs + raw_cash_closing_tpvs)
        ):
            missing_tpvs = [tpv for tpv in raw_cash_closing_tpvs if tpv not in raw_tpvs]
            if missing_tpvs:
                errors.append(
                    "cash_closing_tpvs: every TPV must also be in tpvs; "
                    f"not found: {', '.join(missing_tpvs)}"
                )

        raw_call_date = data.get("call_date")
        raw_estimated_go_live = data.get("estimated_go_live")
        if (
            isinstance(raw_call_date, str)
            and isinstance(raw_estimated_go_live, str)
            and DATE_PATTERN.fullmatch(raw_call_date)
            and DATE_PATTERN.fullmatch(raw_estimated_go_live)
        ):
            try:
                call_date = date.fromisoformat(raw_call_date)
                estimated_go_live = date.fromisoformat(raw_estimated_go_live)
            except ValueError:
                pass
            else:
                if estimated_go_live < call_date:
                    errors.append("estimated_go_live: must not be before call_date")

    if errors:
        raise InputValidationError(errors)
    return handoff


def load_and_validate_input(path: str | Path) -> HandoffInput:
    """Read one UTF-8 JSON file and validate its contents."""
    try:
        with Path(path).open("r", encoding="utf-8") as input_file:
            data = json.load(input_file)
    except FileNotFoundError as exc:
        raise InputValidationError([f"input file: does not exist: {path}"]) from exc
    except json.JSONDecodeError as exc:
        raise InputValidationError([f"input file: must contain valid JSON ({exc.msg})"]) from exc
    except UnicodeDecodeError as exc:
        raise InputValidationError(["input file: must be UTF-8 encoded JSON"]) from exc

    return validate_input(data)
