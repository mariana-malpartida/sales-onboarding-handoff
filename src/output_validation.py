import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, StrictStr, ValidationError, field_validator, model_validator


CHECK_NAMES = (
    "pos_integration_gap",
    "menu_structure",
    "connectivity",
    "printer_compatibility",
)
CHECK_STATUSES = {"blocker", "no_issue", "not_mentioned"}


class OutputValidationError(ValueError):
    """Raised when an LLM result violates the output contract."""

    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("LLM result validation failed:\n" + "\n".join(f"- {error}" for error in errors))


class CheckResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: StrictStr
    description: StrictStr | None
    evidence: StrictStr | None

    @field_validator("status")
    @classmethod
    def validate_status(cls, value: str) -> str:
        if value not in CHECK_STATUSES:
            raise ValueError("must be blocker, no_issue, or not_mentioned")
        return value

    @model_validator(mode="after")
    def validate_status_fields(self) -> "CheckResult":
        if self.status == "blocker" and (
            self.description is None
            or not self.description.strip()
            or self.evidence is None
            or not self.evidence.strip()
        ):
            raise ValueError("blocker requires description and evidence")
        if self.status == "no_issue" and (
            self.description is not None
            or self.evidence is None
            or not self.evidence.strip()
        ):
            raise ValueError("no_issue requires description null and evidence")
        if self.status == "not_mentioned" and (self.description is not None or self.evidence is not None):
            raise ValueError("not_mentioned requires description and evidence null")
        return self


class Checks(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pos_integration_gap: CheckResult
    menu_structure: CheckResult
    connectivity: CheckResult
    printer_compatibility: CheckResult


class OtherBlocker(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: StrictStr = Field(min_length=1)
    evidence: StrictStr = Field(min_length=1)


class Task(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: StrictStr = Field(min_length=1)
    owner: StrictStr | None
    evidence: StrictStr = Field(min_length=1)


class LLMResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    checks: Checks
    other_blockers: list[OtherBlocker]
    tasks: list[Task]


FINAL_STATUSES = {"Not ready", "Ready with open points", "Ready for Phase 1"}


class FinalRecordFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hubspot_deal_id: StrictStr
    client_name: StrictStr
    sales_rep: StrictStr
    call_date: StrictStr
    pos_system: StrictStr
    cash_closing_tpvs: StrictStr
    estimated_go_live: StrictStr | None
    missing_requirements: StrictStr
    blockers: StrictStr
    tasks: StrictStr
    handoff_status: StrictStr
    phase_1_checklist: StrictStr
    validation_status: StrictStr

    @field_validator("handoff_status")
    @classmethod
    def validate_handoff_status(cls, value: str) -> str:
        if value not in FINAL_STATUSES:
            raise ValueError("must be Not ready, Ready with open points, or Ready for Phase 1")
        return value

    @field_validator("call_date", "estimated_go_live")
    @classmethod
    def validate_date_values(cls, value: str | None) -> str | None:
        if value == "":
            raise ValueError("date fields must not be empty strings; use null when estimated_go_live is not known")
        return value

    @field_validator("validation_status")
    @classmethod
    def validate_validation_status(cls, value: str) -> str:
        if value != "Unvalidated":
            raise ValueError("must be Unvalidated when sent by code")
        return value


class FinalRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fields: FinalRecordFields


def validate_final_record(record: Any) -> FinalRecord:
    """Validate the complete Airtable payload immediately before sending."""
    try:
        return FinalRecord.model_validate(record)
    except ValidationError as exc:
        raise OutputValidationError([_format_error(error) for error in exc.errors()]) from exc


def _normalise_text(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().casefold()


def _format_error(error: dict[str, Any]) -> str:
    location = ".".join(str(part) for part in error["loc"])
    message = error["msg"]
    if message.startswith("Value error, "):
        message = message.removeprefix("Value error, ")
    return f"{location}: {message}"


def validate_llm_result(result: Any, call_notes: str) -> LLMResult:
    """Validate shape, allowed values, and provenance of one LLM result."""
    errors: list[str] = []
    try:
        validated = LLMResult.model_validate(result)
    except ValidationError as exc:
        errors.extend(_format_error(error) for error in exc.errors())
        validated = None

    if validated is not None:
        normalised_notes = _normalise_text(call_notes)

        def check_evidence(location: str, value: str | None) -> None:
            if value is not None and _normalise_text(value) not in normalised_notes:
                errors.append(f"{location}: evidence must appear in call_notes")

        for check_name in CHECK_NAMES:
            check_evidence(f"checks.{check_name}.evidence", getattr(validated.checks, check_name).evidence)

        for index, blocker in enumerate(validated.other_blockers):
            check_evidence(f"other_blockers.{index}.evidence", blocker.evidence)

        for index, task in enumerate(validated.tasks):
            check_evidence(f"tasks.{index}.evidence", task.evidence)
            if task.owner is not None:
                normalised_owner = _normalise_text(task.owner)
                if normalised_owner in {"someone", "we", "alguien"}:
                    errors.append(f"tasks.{index}.owner: must be a named person, not {task.owner!r}")
                elif normalised_owner not in normalised_notes:
                    errors.append(f"tasks.{index}.owner: owner must appear in call_notes")

    if errors:
        raise OutputValidationError(errors)
    return validated
