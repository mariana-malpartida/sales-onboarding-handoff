import copy
import json
from pathlib import Path

import pytest

from src.output_validation import OutputValidationError, validate_final_record, validate_llm_result


CALL_NOTES = (
    "The TableFox integration does not sync discounts and they use them every day. "
    "Clara will ask the owner to reorganise the menu. Someone has to review it."
)
ROOT = Path(__file__).parents[1]


def valid_result() -> dict:
    return {
        "checks": {
            "pos_integration_gap": {
                "status": "blocker",
                "description": "The integration does not sync discounts.",
                "evidence": "the tablefox   integration does not sync discounts",
            },
            "menu_structure": {
                "status": "not_mentioned",
                "description": None,
                "evidence": None,
            },
            "connectivity": {
                "status": "not_mentioned",
                "description": None,
                "evidence": None,
            },
            "printer_compatibility": {
                "status": "not_mentioned",
                "description": None,
                "evidence": None,
            },
        },
        "other_blockers": [],
        "tasks": [
            {
                "description": "Ask the owner to reorganise the menu.",
                "owner": " clara ",
                "evidence": "CLARA will ask the owner to reorganise the menu",
            }
        ],
    }


def test_valid_result_accepts_case_and_extra_space_differences() -> None:
    result = validate_llm_result(valid_result(), CALL_NOTES)

    assert result.tasks[0].owner == " clara "


def test_invented_evidence_quote_is_rejected() -> None:
    result = copy.deepcopy(valid_result())
    result["checks"]["pos_integration_gap"]["evidence"] = "The client has an invented printer"

    with pytest.raises(OutputValidationError, match="evidence must appear in call_notes"):
        validate_llm_result(result, CALL_NOTES)


def test_invented_owner_is_rejected() -> None:
    result = copy.deepcopy(valid_result())
    result["tasks"][0]["owner"] = "Marina"

    with pytest.raises(OutputValidationError, match="owner must appear in call_notes"):
        validate_llm_result(result, CALL_NOTES)


@pytest.mark.parametrize("owner", ["someone", "Someone", " we ", "WE", "alguien", "ALGUIEN"])
def test_generic_owners_are_rejected(owner: str) -> None:
    result = copy.deepcopy(valid_result())
    result["tasks"][0]["owner"] = owner

    with pytest.raises(OutputValidationError, match="must be a named person"):
        validate_llm_result(result, CALL_NOTES)


def test_missing_required_result_field_is_rejected() -> None:
    result = copy.deepcopy(valid_result())
    del result["checks"]["connectivity"]

    with pytest.raises(OutputValidationError, match="connectivity"):
        validate_llm_result(result, CALL_NOTES)


def test_invalid_status_and_inconsistent_fields_are_rejected_together() -> None:
    result = copy.deepcopy(valid_result())
    result["checks"]["connectivity"] = {
        "status": "maybe",
        "description": "There might be an issue.",
        "evidence": "not in the notes",
    }

    with pytest.raises(OutputValidationError) as raised:
        validate_llm_result(result, CALL_NOTES)

    assert "connectivity" in str(raised.value)


def test_valid_final_record_is_accepted() -> None:
    record = json.loads((ROOT / "examples/output_valid.json").read_text(encoding="utf-8"))

    validated = validate_final_record(record)

    assert validated.fields.handoff_status == "Ready with open points"
    assert validated.fields.validation_status == "Unvalidated"


def test_rejected_final_record_is_not_accepted() -> None:
    record = json.loads((ROOT / "examples/output_rejected.json").read_text(encoding="utf-8"))

    with pytest.raises(OutputValidationError) as raised:
        validate_final_record(record)

    message = str(raised.value)
    assert "fields.sales_rep" in message
    assert "handoff_status" in message
    assert "validation_status" in message


def test_empty_string_is_rejected_for_date_fields() -> None:
    record = json.loads((ROOT / "examples/output_valid.json").read_text(encoding="utf-8"))
    record["fields"]["estimated_go_live"] = ""

    with pytest.raises(OutputValidationError, match="date fields must not be empty strings"):
        validate_final_record(record)
