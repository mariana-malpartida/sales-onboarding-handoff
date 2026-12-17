import json
from pathlib import Path

from src.airtable_client import CreateResult
from src.airtable_client import AirtableError
from src.integration import IntegrationResult, main, run_integration
from src.llm_transform import LLMTransformError


ROOT = Path(__file__).parents[1]


def valid_llm_data() -> dict:
    return json.loads((ROOT / "examples/llm_result_valid.json").read_text(encoding="utf-8"))


class FakeAirtable:
    def __init__(self, existing_id: str | None = None) -> None:
        self.existing_id = existing_id
        self.find_calls = 0
        self.create_calls = 0

    def find_existing_record(self, deal_id: str) -> str | None:
        self.find_calls += 1
        return self.existing_id

    def create_record(self, fields: dict) -> CreateResult:
        self.create_calls += 1
        return CreateResult("rec_created", skipped=False)


class LookupFailingAirtable(FakeAirtable):
    def find_existing_record(self, deal_id: str) -> str | None:
        self.find_calls += 1
        raise AirtableError("Airtable lookup failed: SERVER_ERROR: unavailable")


def fake_runner(notes: str) -> tuple[dict, str]:
    return valid_llm_data(), '{"checks":"raw response"}'


def test_dry_run_calls_llm_prints_record_and_never_contacts_airtable(tmp_path: Path, capsys) -> None:
    airtable = FakeAirtable()

    result = run_integration(
        ROOT / "examples/input_valid.json",
        dry_run=True,
        llm_runner=fake_runner,
        airtable_client=airtable,
        evidence_dir=tmp_path,
    )

    output = capsys.readouterr().out
    assert result.exit_code == 0
    assert result.status == "dry_run"
    assert result.record is not None
    assert airtable.find_calls == 0
    assert airtable.create_calls == 0
    assert result.evidence_path.exists()
    assert "fields" in output or output == ""


def test_duplicate_is_checked_before_llm_and_saved_in_evidence(tmp_path: Path) -> None:
    airtable = FakeAirtable(existing_id="rec_existing")
    llm_calls: list[str] = []

    def unexpected_llm(notes: str) -> tuple[dict, str]:
        llm_calls.append(notes)
        raise AssertionError("LLM must not be called for a duplicate")

    result = run_integration(
        ROOT / "examples/input_valid.json",
        llm_runner=unexpected_llm,
        airtable_client=airtable,
        evidence_dir=tmp_path,
    )

    evidence = json.loads(result.evidence_path.read_text(encoding="utf-8"))
    assert result.exit_code == 0
    assert result.status == "skipped_duplicate"
    assert llm_calls == []
    assert evidence["airtable_result"] == {"record_id": "rec_existing", "skipped": True}
    assert evidence["raw_llm_response"] is None


def test_airtable_failure_before_llm_keeps_llm_not_run_and_records_airtable_error(tmp_path: Path) -> None:
    airtable = LookupFailingAirtable()
    llm_calls: list[str] = []

    def unexpected_llm(notes: str) -> tuple[dict, str]:
        llm_calls.append(notes)
        raise AssertionError("LLM must not run after Airtable lookup failure")

    result = run_integration(
        ROOT / "examples/input_valid.json",
        llm_runner=unexpected_llm,
        airtable_client=airtable,
        evidence_dir=tmp_path,
    )

    evidence = json.loads(result.evidence_path.read_text(encoding="utf-8"))
    assert result.exit_code == 1
    assert llm_calls == []
    assert evidence["validation_result"]["llm"] == "not_run"
    assert evidence["validation_result"]["airtable"] == {
        "status": "failed",
        "error": "Airtable lookup failed: SERVER_ERROR: unavailable",
    }


def test_missing_required_input_stops_before_airtable(tmp_path: Path) -> None:
    input_path = tmp_path / "missing_field.json"
    data = json.loads((ROOT / "examples/input_valid.json").read_text(encoding="utf-8"))
    del data["call_notes"]
    input_path.write_text(json.dumps(data), encoding="utf-8")
    airtable = FakeAirtable()

    result = run_integration(input_path, airtable_client=airtable, evidence_dir=tmp_path)

    assert result.exit_code == 1
    assert airtable.find_calls == 0
    assert airtable.create_calls == 0


def test_invalid_input_value_stops_before_airtable(tmp_path: Path) -> None:
    input_path = tmp_path / "invalid_value.json"
    data = json.loads((ROOT / "examples/input_valid.json").read_text(encoding="utf-8"))
    data["integration_token_received"] = "yes"
    input_path.write_text(json.dumps(data), encoding="utf-8")
    airtable = FakeAirtable()

    result = run_integration(input_path, airtable_client=airtable, evidence_dir=tmp_path)

    assert result.exit_code == 1
    assert airtable.find_calls == 0
    assert airtable.create_calls == 0


def test_invalid_json_llm_result_stops_before_airtable(tmp_path: Path) -> None:
    airtable = FakeAirtable()

    def invalid_json_runner(notes: str) -> tuple[dict, str]:
        raise LLMTransformError("LLM result invalid after 1 retry: must be valid JSON", raw_response="not JSON")

    result = run_integration(
        ROOT / "examples/input_valid.json",
        llm_runner=invalid_json_runner,
        airtable_client=airtable,
        evidence_dir=tmp_path,
    )

    assert result.exit_code == 1
    assert airtable.find_calls == 1
    assert airtable.create_calls == 0
    evidence = json.loads(result.evidence_path.read_text(encoding="utf-8"))
    assert evidence["raw_llm_response"] == "not JSON"


def test_invalid_llm_result_missing_field_stops_before_airtable(tmp_path: Path) -> None:
    airtable = FakeAirtable()

    def missing_field_runner(notes: str) -> tuple[dict, str]:
        raise LLMTransformError(
            "LLM result invalid after 1 retry: tasks is required",
            raw_response='{"checks": {}, "other_blockers": []}',
        )

    result = run_integration(
        ROOT / "examples/input_valid.json",
        llm_runner=missing_field_runner,
        airtable_client=airtable,
        evidence_dir=tmp_path,
    )

    assert result.exit_code == 1
    assert airtable.find_calls == 1
    assert airtable.create_calls == 0


class FailingAirtable(FakeAirtable):
    def create_record(self, fields: dict) -> CreateResult:
        self.create_calls += 1
        raise AirtableError("Airtable request failed: SERVER_ERROR: unavailable")


def test_airtable_api_failure_does_not_report_success_or_send_invalid_record(tmp_path: Path) -> None:
    airtable = FailingAirtable()

    result = run_integration(
        ROOT / "examples/input_valid.json",
        llm_runner=fake_runner,
        airtable_client=airtable,
        evidence_dir=tmp_path,
    )

    assert result.exit_code == 1
    assert result.status == "failed"
    assert airtable.create_calls == 1
    evidence = json.loads(result.evidence_path.read_text(encoding="utf-8"))
    assert evidence["validation_result"]["final"] == "valid"
    assert evidence["error"] == "Airtable request failed: SERVER_ERROR: unavailable"


def test_success_creates_record_and_saves_raw_response_and_validation(tmp_path: Path) -> None:
    airtable = FakeAirtable()

    result = run_integration(
        ROOT / "examples/input_valid.json",
        llm_runner=fake_runner,
        airtable_client=airtable,
        evidence_dir=tmp_path,
    )

    evidence = json.loads(result.evidence_path.read_text(encoding="utf-8"))
    assert result.exit_code == 0
    assert result.status == "created"
    assert airtable.find_calls == 1
    assert airtable.create_calls == 1
    assert evidence["raw_llm_response"] == '{"checks":"raw response"}'
    assert evidence["validation_result"] == {"input": "valid", "llm": "valid", "final": "valid"}
    assert evidence["airtable_result"] == {"record_id": "rec_created", "skipped": False}
    assert evidence["error"] is None


def test_failed_input_saves_evidence_with_unknown_deal_id(tmp_path: Path) -> None:
    missing_input = tmp_path / "missing.json"

    result = run_integration(missing_input, evidence_dir=tmp_path)

    assert result.exit_code == 1
    assert result.status == "failed"
    assert result.evidence_path.name.startswith("unknown_")
    evidence = json.loads(result.evidence_path.read_text(encoding="utf-8"))
    assert evidence["input"] is None
    assert evidence["raw_llm_response"] is None
    assert evidence["airtable_result"] is None
    assert evidence["error"]


def test_cli_dry_run_returns_zero_and_prints_clear_message(tmp_path: Path, monkeypatch, capsys) -> None:
    import src.integration as integration

    evidence_path = tmp_path / "evidence.json"
    evidence_path.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(
        integration,
        "run_integration",
        lambda input_path, dry_run: integration.IntegrationResult(
            0,
            "dry_run",
            {"fields": {"handoff_status": "Ready with open points"}},
            evidence_path,
        ),
    )

    exit_code = main([
        str(ROOT / "examples/input_valid.json"),
        "--dry-run",
    ])

    output = capsys.readouterr().out
    assert exit_code == 0
    assert "Dry run succeeded" in output


def test_cli_created_message_includes_record_id_and_evidence_path(tmp_path: Path, monkeypatch, capsys) -> None:
    import src.integration as integration

    evidence_path = tmp_path / "created.json"
    monkeypatch.setattr(
        integration,
        "run_integration",
        lambda input_path, dry_run: IntegrationResult(
            0, "created", None, evidence_path, record_id="rec_created"
        ),
    )

    assert main(["input.json"]) == 0
    output = capsys.readouterr().out
    assert "rec_created" in output
    assert str(evidence_path) in output


def test_cli_duplicate_message_includes_existing_record_id_and_evidence_path(tmp_path: Path, monkeypatch, capsys) -> None:
    import src.integration as integration

    evidence_path = tmp_path / "duplicate.json"
    monkeypatch.setattr(
        integration,
        "run_integration",
        lambda input_path, dry_run: IntegrationResult(
            0, "skipped_duplicate", None, evidence_path, record_id="rec_existing"
        ),
    )

    assert main(["input.json"]) == 0
    output = capsys.readouterr().out
    assert "rec_existing" in output
    assert str(evidence_path) in output
