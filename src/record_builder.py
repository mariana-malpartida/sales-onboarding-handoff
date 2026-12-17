from typing import Any

from .input_validation import HandoffInput
from .output_validation import LLMResult


CHECK_NAMES = (
    "pos_integration_gap",
    "menu_structure",
    "connectivity",
    "printer_compatibility",
)


def _missing_requirements(handoff: HandoffInput) -> list[str]:
    missing: list[str] = []
    if not handoff.integration_token_received:
        missing.append("Integration token")
    if not handoff.bank_fuc_received:
        missing.append("Bank FUC")
    if not handoff.hardware_ready_to_ship:
        missing.append("Hardware")
    return missing


def _blocker_items(llm_result: LLMResult) -> list[tuple[str, str]]:
    blockers: list[tuple[str, str]] = []
    for check_name in CHECK_NAMES:
        check = getattr(llm_result.checks, check_name)
        if check.status == "blocker":
            blockers.append((f"[{check_name}]", check.description or ""))
    blockers.extend(("[other]", blocker.description) for blocker in llm_result.other_blockers)
    return blockers


def _format_tasks(llm_result: LLMResult) -> str:
    return "\n".join(
        f"{task.description} (Owner: {task.owner if task.owner is not None else 'MISSING'})"
        for task in llm_result.tasks
    )


def _status(handoff: HandoffInput, llm_result: LLMResult, blockers: list[tuple[str, str]]) -> str:
    if _missing_requirements(handoff):
        return "Not ready"

    has_unowned_task = any(task.owner is None for task in llm_result.tasks)
    has_unmentioned_check = any(
        getattr(llm_result.checks, check_name).status == "not_mentioned"
        for check_name in CHECK_NAMES
    )
    if blockers or has_unowned_task or has_unmentioned_check or not handoff.cash_closing_tpvs:
        return "Ready with open points"
    return "Ready for Phase 1"


def _checklist(handoff: HandoffInput, llm_result: LLMResult, blockers: list[tuple[str, str]]) -> str:
    lines: list[str] = []
    if handoff.cash_closing_tpvs:
        lines.append(f"Confirm cash closing TPVs: {', '.join(handoff.cash_closing_tpvs)}")
    else:
        lines.append("Confirm cash closing TPVs: not known yet")

    lines.extend(f"Resolve: {description}" for _, description in blockers)
    lines.extend(
        f"Ask about: {check_name}"
        for check_name in CHECK_NAMES
        if getattr(llm_result.checks, check_name).status == "not_mentioned"
    )
    if handoff.estimated_go_live:
        lines.append(f"Confirm go-live date: {handoff.estimated_go_live}")
    else:
        lines.append("Confirm or set go-live date")
    return "\n".join(lines)


def build_record(handoff: HandoffInput, llm_result: LLMResult) -> dict[str, Any]:
    """Build the exact Airtable payload from code-owned and LLM-owned values."""
    blockers = _blocker_items(llm_result)
    missing = _missing_requirements(handoff)
    fields = {
        "hubspot_deal_id": handoff.hubspot_deal_id,
        "client_name": handoff.client_name,
        "sales_rep": handoff.sales_rep,
        "call_date": handoff.call_date,
        "pos_system": handoff.pos_system,
        "cash_closing_tpvs": ", ".join(handoff.cash_closing_tpvs),
        "estimated_go_live": handoff.estimated_go_live or "",
        "missing_requirements": "\n".join(missing),
        "blockers": "\n".join(f"{label} {description}" for label, description in blockers),
        "tasks": _format_tasks(llm_result),
        "handoff_status": _status(handoff, llm_result, blockers),
        "phase_1_checklist": _checklist(handoff, llm_result, blockers),
        "validation_status": "Unvalidated",
    }
    return {"fields": fields}
