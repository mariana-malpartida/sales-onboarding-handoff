# Agent instructions

Read this file and `contracts.md` before writing any code. If they disagree, or something is unclear, stop and ask.

## Project purpose

A command-line Python app that reads one sales-to-onboarding handoff from a JSON file, uses one LLM call to extract blockers and tasks from the call notes, and creates one validated record in Airtable.

It shows the onboarding team whether Phase 1 can start, what is blocking it, and what to confirm with the client.

## Active scope

- One input: a simulated HubSpot export as a JSON file.
- One LLM transformation: `call_notes` to blockers and tasks.
- One destination: the Airtable table `Handoffs`.
- Validation before the LLM, after the LLM, and before sending.
- The six failure cases in `contracts.md`, section 4.

## System contracts

`contracts.md` is the source of truth for fields, types, allowed values, status rules and error handling. Do not add, rename or remove a field in code. If a contract needs to change, propose the change and wait for approval.

Code decides IDs, dates, the POS check, requirements, cash closing TPVs, the status and the checklist. The LLM never decides them.

## Repository map

| Path | Purpose |
|---|---|
| `contracts.md` | Input, LLM and output contracts |
| `src/config.py` | Environment variables and the list of integrated POS systems |
| `src/input_validation.py` | Checks the input file |
| `src/llm_transform.py` | Prompt and LLM call |
| `src/output_validation.py` | Checks the LLM result and the final record |
| `src/record_builder.py` | Status, checklist and Airtable fields |
| `src/airtable_client.py` | Duplicate check, create, retries |
| `src/integration.py` | Runs the full flow and saves evidence |
| `examples/` | Valid and invalid input, LLM result, output record |
| `evidence/` | Saved results of real runs |
| `tests/` | Automated tests |

## Technical choices

- Python 3.10 or later, `pydantic` version 2 for validation, `requests` for Airtable, the `openai` package for the LLM, `python-dotenv` for settings, `pytest` for tests.
- Simple functions with short comments that explain why. No frameworks.
- Error messages name the field and the rule that failed.
- Exit code 0 for success or a skipped duplicate, 1 for any failure.

## Commands

```bash
pip install -r requirements.txt

# Full run
python -m src.integration examples/input_valid.json

# Full run without sending to Airtable
python -m src.integration examples/input_valid.json --dry-run

# Tests
python -m pytest
```

Tests must not call the real LLM or the real Airtable API. Use fake responses.

## Build order

Work on one step at a time. After each step, run the tests, explain what changed in plain language, and wait for approval.

1. Project files, `config.py` and the files in `examples/`, copied from `contracts.md`.
2. Input validation and its tests.
3. Airtable client and its tests, using a fixed record and no LLM.
4. LLM call, LLM result validation and their tests.
5. Record builder and full flow, with `--dry-run`.
6. Failure cases, evidence files and README.

## Rules for handling secrets

- Read keys only from environment variables: `OPENAI_API_KEY`, `OPENAI_MODEL`, `AIRTABLE_TOKEN`, `AIRTABLE_BASE_ID`.
- Never open, print or edit `.env`. Only `.env.example` may be changed, with names and no values.
- `.env` must be in `.gitignore` before the first commit.
- Never write keys, integration tokens or FUC values in code, logs, examples, tests or evidence.

## Rules for changing files

- Change only the files needed for the current step.
- Do not edit `contracts.md` or `agents.md` without approval.
- Do not delete files or evidence without approval.
- Do not add a dependency without saying why.
- Do not weaken or remove a test to make it pass.
- Do not commit or push. The project owner does that.

## Out of scope

- Agents, MCP and RAG.
- A live HubSpot connection.
- Updating existing Airtable records.
- Several restaurants in one deal.
- A web interface, user accounts or a multi-tenant product.
- Any third system, such as Slack or email.
- Real client data.

## Definition of done

- The valid example creates one correct record in Airtable.
- Running it again is skipped as a duplicate.
- All six failure cases have a passing test, and none sends invalid data to Airtable.
- Evidence exists for one successful run and at least two failed runs.
- The README lets another student install and run the project from zero.
- No secrets are in the repository.
