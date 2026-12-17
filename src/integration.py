import argparse
import json
import os
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .airtable_client import AirtableClient, AirtableError, CreateResult
from .config import AIRTABLE_BASE_ID, AIRTABLE_TOKEN, OPENAI_MODEL
from .input_validation import HandoffInput, InputValidationError, load_and_validate_input
from .llm_transform import (
    LLMTransformError,
    extract_blockers_and_tasks_with_raw,
)
from .output_validation import (
    OutputValidationError,
    validate_final_record,
    validate_llm_result,
)
from .record_builder import build_record


@dataclass(frozen=True)
class IntegrationResult:
    exit_code: int
    status: str
    record: dict[str, Any] | None
    evidence_path: Path
    error: str | None = None
    record_id: str | None = None


LLMRunner = Callable[[str], tuple[dict[str, Any], str]]


def _redact_text(value: str) -> str:
    redacted = value
    for secret in (os.getenv("OPENAI_API_KEY"), os.getenv("AIRTABLE_TOKEN")):
        if secret:
            redacted = redacted.replace(secret, "[REDACTED]")
    redacted = re.sub(
        r"(?i)(bearer\s+)[^\s,;]+",
        r"\1[REDACTED]",
        redacted,
    )
    redacted = re.sub(
        r"(?i)((?:openai[_ -]?api[_ -]?key|airtable[_ -]?token)\s*[:=]\s*)[^\s,;]+",
        r"\1[REDACTED]",
        redacted,
    )
    return redacted


def _redact_for_evidence(value: Any, key: str = "") -> Any:
    lower_key = key.casefold()
    if isinstance(value, dict):
        return {name: _redact_for_evidence(item, name) for name, item in value.items()}
    if isinstance(value, list):
        return [_redact_for_evidence(item, key) for item in value]
    if isinstance(value, str):
        if (
            ("token" in lower_key and not lower_key.endswith("_received"))
            or ("api_key" in lower_key)
            or ("secret" in lower_key)
            or ("fuc" in lower_key and not lower_key.endswith("_received"))
        ):
            return "[REDACTED]"
        return _redact_text(value)
    return value


def _read_input_for_evidence(input_path: str | Path) -> Any:
    try:
        with Path(input_path).open("r", encoding="utf-8") as input_file:
            return _redact_for_evidence(json.load(input_file))
    except (FileNotFoundError, json.JSONDecodeError, UnicodeDecodeError, OSError):
        return None


def _evidence_path(evidence_dir: Path, deal_id: str) -> Path:
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return evidence_dir / f"{deal_id}_{timestamp}.json"


def _save_evidence(
    evidence_dir: Path,
    deal_id: str,
    *,
    input_data: Any,
    raw_llm_response: Any,
    validation_result: dict[str, Any],
    airtable_result: Any,
    error: str | None,
) -> Path:
    evidence_dir.mkdir(parents=True, exist_ok=True)
    path = _evidence_path(evidence_dir, deal_id)
    payload = {
        "input": _redact_for_evidence(input_data),
        "raw_llm_response": _redact_for_evidence(raw_llm_response),
        "validation_result": _redact_for_evidence(validation_result),
        "airtable_result": _redact_for_evidence(airtable_result),
        "error": _redact_for_evidence(error),
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _deal_id_from_input(input_data: Any) -> str:
    if isinstance(input_data, dict):
        deal_id = input_data.get("hubspot_deal_id")
        if isinstance(deal_id, str) and re.fullmatch(r"[0-9]+", deal_id):
            return deal_id
    return "unknown"


def _create_airtable_client() -> AirtableClient:
    if not AIRTABLE_BASE_ID or not AIRTABLE_TOKEN:
        raise RuntimeError("AIRTABLE_BASE_ID and AIRTABLE_TOKEN must be configured")
    return AirtableClient(AIRTABLE_BASE_ID, AIRTABLE_TOKEN)


def run_integration(
    input_path: str | Path,
    *,
    dry_run: bool = False,
    llm_runner: LLMRunner | None = None,
    airtable_client: Any | None = None,
    evidence_dir: str | Path = "evidence",
) -> IntegrationResult:
    """Run validation, duplicate check, LLM extraction, building, validation, and sending."""
    evidence_root = Path(evidence_dir)
    raw_input = _read_input_for_evidence(input_path)
    deal_id = _deal_id_from_input(raw_input)
    validation_result: dict[str, Any] = {"input": "not_run", "llm": "not_run", "final": "not_run"}
    raw_llm_response: Any = None
    airtable_result: Any = None
    llm_started = False

    try:
        handoff = load_and_validate_input(input_path)
        raw_input = _redact_for_evidence(handoff.model_dump())
        deal_id = handoff.hubspot_deal_id
        validation_result["input"] = "valid"
    except InputValidationError as exc:
        validation_result["input"] = {"status": "invalid", "errors": exc.errors}
        evidence_path = _save_evidence(
            evidence_root,
            deal_id,
            input_data=raw_input,
            raw_llm_response=None,
            validation_result=validation_result,
            airtable_result=None,
            error=str(exc),
        )
        return IntegrationResult(1, "failed", None, evidence_path, str(exc))

    try:
        client = None if dry_run else (airtable_client or _create_airtable_client())
        if client is not None:
            existing_id = client.find_existing_record(handoff.hubspot_deal_id)
            if existing_id is not None:
                airtable_result = {"record_id": existing_id, "skipped": True}
                evidence_path = _save_evidence(
                    evidence_root,
                    deal_id,
                    input_data=raw_input,
                    raw_llm_response=None,
                    validation_result=validation_result,
                    airtable_result=airtable_result,
                    error=None,
                )
                return IntegrationResult(0, "skipped_duplicate", None, evidence_path, record_id=existing_id)

        runner = llm_runner or (
            lambda notes: extract_blockers_and_tasks_with_raw(notes, model=OPENAI_MODEL)
        )
        llm_started = True
        llm_data, raw_llm_response = runner(handoff.call_notes)
        validate_llm_result(llm_data, handoff.call_notes)
        validation_result["llm"] = "valid"
        record = build_record(handoff, validate_llm_result(llm_data, handoff.call_notes))
        validated_record = validate_final_record(record)
        record = validated_record.model_dump()
        validation_result["final"] = "valid"

        if dry_run:
            airtable_result = {"dry_run": True, "sent": False}
            evidence_path = _save_evidence(
                evidence_root,
                deal_id,
                input_data=raw_input,
                raw_llm_response=raw_llm_response,
                validation_result=validation_result,
                airtable_result=airtable_result,
                error=None,
            )
            return IntegrationResult(0, "dry_run", record, evidence_path)

        created: CreateResult = client.create_record(record["fields"])
        airtable_result = {"record_id": created.record_id, "skipped": created.skipped}
        evidence_path = _save_evidence(
            evidence_root,
            deal_id,
            input_data=raw_input,
            raw_llm_response=raw_llm_response,
            validation_result=validation_result,
            airtable_result=airtable_result,
            error=None,
        )
        status = "skipped_duplicate" if created.skipped else "created"
        return IntegrationResult(0, status, record, evidence_path, record_id=created.record_id)
    except (LLMTransformError, OutputValidationError, RuntimeError) as exc:
        if isinstance(exc, LLMTransformError) and exc.raw_response is not None:
            raw_llm_response = exc.raw_response
        if not llm_started and isinstance(exc, (AirtableError, RuntimeError)):
            validation_result["airtable"] = {"status": "failed", "error": str(exc)}
        elif isinstance(exc, OutputValidationError):
            stage = "final" if validation_result["llm"] == "valid" else "llm"
            validation_result[stage] = {"status": "invalid", "errors": exc.errors}
        elif validation_result["llm"] == "not_run":
            validation_result["llm"] = {"status": "invalid", "errors": [str(exc)]}
        evidence_path = _save_evidence(
            evidence_root,
            deal_id,
            input_data=raw_input,
            raw_llm_response=raw_llm_response,
            validation_result=validation_result,
            airtable_result=airtable_result,
            error=str(exc),
        )
        return IntegrationResult(1, "failed", None, evidence_path, str(exc))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Create one sales-to-onboarding Airtable handoff")
    parser.add_argument("input_path")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    result = run_integration(args.input_path, dry_run=args.dry_run)
    if result.status == "dry_run":
        print("Dry run succeeded; Airtable was not contacted.")
        print(json.dumps(result.record, ensure_ascii=False, indent=2))
    elif result.status == "created":
        print(f"Created Airtable record ID: {result.record_id}")
        print(f"Evidence: {result.evidence_path}")
    elif result.status == "skipped_duplicate":
        print(f"Skipped duplicate; existing Airtable record ID: {result.record_id}")
        print(f"Evidence: {result.evidence_path}")
    else:
        print(f"Run failed: {result.error}", file=sys.stderr)
    return result.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
