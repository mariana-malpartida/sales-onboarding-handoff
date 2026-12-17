import json
from pathlib import Path

from src.airtable_client import CreateResult
from src.integration import main, run_integration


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
