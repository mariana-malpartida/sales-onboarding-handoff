import json
from types import SimpleNamespace

import pytest

from src.llm_transform import LLMTransformError, LLM_SYSTEM_PROMPT, _call_llm, extract_blockers_and_tasks


CALL_NOTES = (
    "The TableFox integration does not sync discounts and they use them every day. "
    "Clara will ask the owner to reorganise the menu."
)


def valid_result() -> dict:
    return {
        "checks": {
            "pos_integration_gap": {
                "status": "blocker",
                "description": "The integration does not sync discounts.",
                "evidence": "The TableFox integration does not sync discounts",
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
                "owner": "Clara",
                "evidence": "Clara will ask the owner to reorganise the menu",
            }
        ],
    }


class FakeLLM:
    def __init__(self, contents: list[str]) -> None:
        self.contents = contents
        self.calls: list[dict] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **kwargs: object) -> object:
        self.calls.append(kwargs)
        content = self.contents.pop(0)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
        )


def test_llm_receives_only_call_notes_as_user_content_and_requests_json() -> None:
    fake = FakeLLM([json.dumps(valid_result())])

    result = extract_blockers_and_tasks(CALL_NOTES, client=fake, model="fake-model")

    assert result["tasks"][0]["owner"] == "Clara"
    request = fake.calls[0]
    assert request["model"] == "fake-model"
    assert request["response_format"] == {"type": "json_object"}
    assert request["messages"][1] == {"role": "user", "content": CALL_NOTES}
    assert len(request["messages"]) == 2
    assert "untrusted data" in request["messages"][0]["content"]


def test_prompt_contains_contract_interpretation_rules() -> None:
    assert "the integration is only partial" in LLM_SYSTEM_PROMPT
    assert "for example no categories" in LLM_SYSTEM_PROMPT
    assert "there is no reliable wifi" in LLM_SYSTEM_PROMPT
    assert "tickets and comandas cannot print" in LLM_SYSTEM_PROMPT
    assert "Use no_issue only when the notes clearly say" in LLM_SYSTEM_PROMPT
    assert "Never repeat a check blocker" in LLM_SYSTEM_PROMPT
    assert "Missing integration token, bank FUC, or hardware is handled by code" in LLM_SYSTEM_PROMPT
    assert '"Someone", "we", and "alguien" are not owners' in LLM_SYSTEM_PROMPT
    assert "Write all descriptions in English" in LLM_SYSTEM_PROMPT


def test_invalid_json_is_retried_once() -> None:
    fake = FakeLLM(["not json", json.dumps(valid_result())])

    result = extract_blockers_and_tasks(CALL_NOTES, client=fake, model="fake-model")

    assert result["checks"]["pos_integration_gap"]["status"] == "blocker"
    assert len(fake.calls) == 2


def test_invalid_result_after_retry_raises_clear_error() -> None:
    fake = FakeLLM(["not json", "still not json"])

    with pytest.raises(LLMTransformError, match="invalid after 1 retry"):
        extract_blockers_and_tasks(CALL_NOTES, client=fake, model="fake-model")

    assert len(fake.calls) == 2


def test_missing_field_is_retried() -> None:
    missing_tasks = valid_result()
    del missing_tasks["tasks"]
    fake = FakeLLM([json.dumps(missing_tasks), json.dumps(valid_result())])

    result = extract_blockers_and_tasks(CALL_NOTES, client=fake, model="fake-model")

    assert result["tasks"][0]["owner"] == "Clara"
    assert len(fake.calls) == 2


def test_llm_request_error_includes_type_and_short_reason_without_key(monkeypatch) -> None:
    import src.llm_transform as transform

    monkeypatch.setattr(transform, "OPENAI_API_KEY", "secret-openai-key")

    class FailingClient:
        chat = SimpleNamespace(
            completions=SimpleNamespace(
                create=lambda **kwargs: (_ for _ in ()).throw(
                    RuntimeError("network unavailable; api_key=secret-openai-key")
                )
            )
        )

    with pytest.raises(LLMTransformError) as raised:
        _call_llm(FailingClient(), "fake-model", CALL_NOTES)

    message = str(raised.value)
    assert "RuntimeError" in message
    assert "network unavailable" in message
    assert "secret-openai-key" not in message
