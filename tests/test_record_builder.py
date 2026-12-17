import json
from pathlib import Path

import pytest

from src.input_validation import HandoffInput
from src.output_validation import LLMResult
from src.record_builder import build_record


ROOT = Path(__file__).parents[1]


def example_input() -> HandoffInput:
    data = json.loads((ROOT / "examples/input_valid.json").read_text(encoding="utf-8"))
    return HandoffInput.model_validate(data)


def example_llm_result() -> LLMResult:
    data = json.loads((ROOT / "examples/llm_result_valid.json").read_text(encoding="utf-8"))
    return LLMResult.model_validate(data)


def test_valid_examples_build_exact_output_example() -> None:
    actual = build_record(example_input(), example_llm_result())
    expected = json.loads((ROOT / "examples/output_valid.json").read_text(encoding="utf-8"))

    assert actual == expected


@pytest.mark.parametrize(
    ("requirement", "expected_line"),
    [
        ("integration_token_received", "Integration token"),
        ("bank_fuc_received", "Bank FUC"),
        ("hardware_ready_to_ship", "Hardware"),
    ],
)
def test_missing_requirements_are_one_per_line(requirement: str, expected_line: str) -> None:
    handoff_data = example_input().model_dump()
    handoff_data[requirement] = False

    record = build_record(HandoffInput.model_validate(handoff_data), example_llm_result())

    assert record["fields"]["handoff_status"] == "Not ready"
    assert record["fields"]["missing_requirements"] == expected_line


def test_all_missing_requirements_keep_contract_order() -> None:
    handoff_data = example_input().model_dump()
    handoff_data.update({
        "integration_token_received": False,
        "bank_fuc_received": False,
        "hardware_ready_to_ship": False,
    })

    record = build_record(HandoffInput.model_validate(handoff_data), example_llm_result())

    assert record["fields"]["missing_requirements"] == "Integration token\nBank FUC\nHardware"


def test_ready_for_phase_1_status() -> None:
    handoff = example_input()
    result = example_llm_result().model_dump()
    for check in result["checks"].values():
        check["status"] = "no_issue"
        check["description"] = None
        check["evidence"] = "The topic is fine"
    result["checks"]["printer_compatibility"]["evidence"] = "The printer is fine"
    result["tasks"] = [{
        "description": "Confirm the setup.",
        "owner": "Clara",
        "evidence": "Clara",
    }]

    record = build_record(handoff, LLMResult.model_validate(result))

    assert record["fields"]["handoff_status"] == "Ready for Phase 1"


def test_ready_with_open_points_for_blocker_not_mentioned_or_unowned_task() -> None:
    record = build_record(example_input(), example_llm_result())

    assert record["fields"]["handoff_status"] == "Ready with open points"


def test_not_ready_input_sends_null_for_unknown_go_live_date() -> None:
    data = json.loads((ROOT / "examples/input_not_ready.json").read_text(encoding="utf-8"))
    handoff = HandoffInput.model_validate(data)

    record = build_record(handoff, example_llm_result())

    assert record["fields"]["estimated_go_live"] is None
    assert record["fields"]["handoff_status"] == "Not ready"
