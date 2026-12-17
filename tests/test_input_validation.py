import json
from pathlib import Path

import pytest

from src.input_validation import InputValidationError, load_and_validate_input, validate_input


EXAMPLES = Path(__file__).parents[1] / "examples"


def read_example(name: str) -> dict:
    return json.loads((EXAMPLES / name).read_text(encoding="utf-8"))


def test_valid_input_is_accepted() -> None:
    handoff = load_and_validate_input(EXAMPLES / "input_valid.json")

    assert handoff.hubspot_deal_id == "9000000001"
    assert handoff.pos_system == "TableFox"


def test_invalid_example_reports_all_contract_errors() -> None:
    with pytest.raises(InputValidationError) as raised:
        validate_input(read_example("input_invalid.json"))

    message = str(raised.value)
    assert "pos_system" in message
    assert "integration_token_received" in message
    assert "cash_closing_tpvs" in message
    assert "call_notes" in message
    assert len(raised.value.errors) == 4


@pytest.mark.parametrize("bad_boolean", ["yes", 1, 0, "false"])
def test_boolean_fields_reject_non_boolean_values(bad_boolean: object) -> None:
    data = read_example("input_valid.json")
    data["integration_token_received"] = bad_boolean

    with pytest.raises(InputValidationError) as raised:
        validate_input(data)

    assert "integration_token_received" in str(raised.value)


def test_extra_fields_are_rejected() -> None:
    data = read_example("input_valid.json")
    data["unexpected"] = "not allowed"

    with pytest.raises(InputValidationError) as raised:
        validate_input(data)

    assert "unexpected" in str(raised.value)


def test_cross_field_rules_are_reported_together() -> None:
    data = read_example("input_valid.json")
    data["cash_closing_tpvs"] = ["TPV-99"]
    data["estimated_go_live"] = "2026-12-13"

    with pytest.raises(InputValidationError) as raised:
        validate_input(data)

    message = str(raised.value)
    assert "cash_closing_tpvs" in message
    assert "estimated_go_live" in message
    assert len(raised.value.errors) == 2


def test_duplicate_tpvs_are_rejected() -> None:
    data = read_example("input_valid.json")
    data["tpvs"] = ["TPV-01", "TPV-01"]

    with pytest.raises(InputValidationError) as raised:
        validate_input(data)

    assert "tpvs" in str(raised.value)


def test_short_call_notes_are_rejected() -> None:
    data = read_example("input_valid.json")
    data["call_notes"] = "Too short"

    with pytest.raises(InputValidationError) as raised:
        validate_input(data)

    assert "call_notes" in str(raised.value)
