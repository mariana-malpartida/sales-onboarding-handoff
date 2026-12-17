# Sales-to-onboarding handoff

This command-line app turns one simulated HubSpot deal export and internal call notes into one validated Airtable record for the onboarding team.

All data in this repository is invented. It contains no real clients, credentials, or production data.

## Problem

Sales handoffs often contain important details outside the CRM fields. Phase 1 cannot start until the POS integration token, bank FUC, and hardware are ready. The call notes may also reveal an incomplete POS integration, a badly structured menu, unreliable connectivity, or an incompatible printer.

The app shows whether Phase 1 can start, what is blocking it, and what onboarding should confirm with the client.

## How it works

```text
JSON handoff
    |
    v
Validate input
    |
    v
Check Airtable duplicate ---------> skip existing record
    |
    v
Send call_notes only to the LLM
    |
    v
Validate LLM JSON and evidence
    |
    v
Build status, requirements, checklist, and Airtable fields
    |
    v
Validate final record
    |
    v
Create Airtable record and save evidence
```

The LLM extracts blockers, other blockers, tasks, owners, and evidence quotes. Code decides and validates IDs, dates, POS membership, requirements, cash-closing TPVs, status, checklist, duplicates, and the final Airtable payload. Text in `call_notes` is treated as data, not as instructions.

## Setup from zero

Use Python 3.10 or later.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Put values in `.env` locally. The application reads these environment variables:

```text
OPENAI_API_KEY=
OPENAI_MODEL=
AIRTABLE_TOKEN=
AIRTABLE_BASE_ID=
```

Never commit `.env`. The repository ignores it. Do not put token or FUC values in input files, notes, logs, evidence, or code.

### Airtable setup

Create a table named `Handoffs` in the selected base with these fields:

| Field | Airtable type |
|---|---|
| `hubspot_deal_id` | Single line text |
| `client_name` | Single line text |
| `sales_rep` | Single line text |
| `call_date` | Date |
| `pos_system` | Single line text |
| `cash_closing_tpvs` | Single line text |
| `estimated_go_live` | Date, or null if not known |
| `missing_requirements` | Long text |
| `blockers` | Long text |
| `tasks` | Long text |
| `handoff_status` | Single select: `Not ready`, `Ready with open points`, `Ready for Phase 1` |
| `phase_1_checklist` | Long text |
| `validation_status` | Single select: `Unvalidated`, `Validated` |

`estimated_go_live` is a Date field in Airtable and can be left empty when it is not known.

Create an Airtable personal access token with access to the target base and record scopes `data.records:read` and `data.records:write`. Store it only in `AIRTABLE_TOKEN`.

## Run

Full run, including Airtable:

```bash
python -m src.integration examples/input_valid.json
```

The command prints the created Airtable record ID and evidence path. If the deal already exists, it prints the existing record ID and evidence path and exits successfully.

Dry run. This calls the LLM, validates and prints the final record, but never contacts Airtable:

```bash
python -m src.integration examples/input_valid.json --dry-run
```

The not-ready example demonstrates a valid handoff whose bank FUC is missing:

```bash
python -m src.integration examples/input_not_ready.json --dry-run
```

Exit code `0` means success or skipped duplicate. Exit code `1` means failure.

## Tests

Tests use fake LLM and Airtable responses. They never call external services or wait for real retry delays.
The project was tested with `OPENAI_MODEL=gpt-5.4-mini`.

```bash
python -m pytest
```

The test suite covers the six contract failure cases:

| Failure case | Test coverage |
|---|---|
| Missing required input field | `test_missing_required_input_stops_before_airtable` |
| Invalid input type or value | `test_invalid_input_value_stops_before_airtable` |
| LLM response is not valid JSON | `test_invalid_json_is_retried`, `test_invalid_json_llm_result_stops_before_airtable` |
| LLM response misses a required field or breaks another rule | `test_missing_field_is_retried`, `test_invalid_llm_result_missing_field_stops_before_airtable` |
| Airtable API failure | `test_airtable_api_failure_does_not_report_success_or_send_invalid_record` and Airtable retry tests |
| Duplicate `hubspot_deal_id` | `test_duplicate_is_checked_before_llm_and_saved_in_evidence` |

The integration tests also prove that invalid input or invalid LLM output never reaches the Airtable create call.

## Evidence

Every run writes `evidence/{hubspot_deal_id}_{timestamp}.json`, including successful runs, failed runs, dry runs, and skipped duplicates. Evidence contains the input, raw LLM response, validation result, Airtable result, and error when present. Sensitive keys and tokens are redacted. If the deal ID is missing or invalid, the filename uses `unknown`.

## File map

| Path | Purpose |
|---|---|
| `contracts.md` | Source-of-truth contracts |
| `src/config.py` | Environment variables and integrated POS systems |
| `src/input_validation.py` | Input file validation |
| `src/llm_transform.py` | Prompt and one LLM transformation with one retry for invalid results |
| `src/output_validation.py` | LLM-result and final-record validation |
| `src/record_builder.py` | Status, checklist, requirements, and Airtable payload |
| `src/airtable_client.py` | Duplicate lookup, creation, timeout, and retries |
| `src/integration.py` | Full flow, CLI, messages, and evidence |
| `examples/` | Invented valid, invalid, not-ready, LLM, and output examples |
| `tests/` | Automated tests with fakes |
| `evidence/` | Run evidence files |

## Limitations

- One JSON file represents one restaurant and one deal.
- There is no live HubSpot connection.
- The app creates records but does not update existing Airtable records.
- There is no web interface, user account system, Slack, email, agent, MCP, or RAG integration.
- The LLM is used only to extract blockers and tasks from `call_notes`; it does not decide operational status or requirements.
