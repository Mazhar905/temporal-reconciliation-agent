"""Temporal activities: everything that touches the outside world (DB, Claude API, files)."""
import json
import os
from dataclasses import asdict
from pathlib import Path

from temporalio import activity
from temporalio.exceptions import ApplicationError

from . import db, tools
from .shared import LLMRequest, LLMResponse, ReconSummary, Ticket, ToolCall

MODEL = os.getenv("CLAUDE_MODEL", "claude-opus-5-5")
TICKETS_DIR = os.getenv("TICKETS_DIR", "tickets")


@activity.defn
async def reconcile(day: str) -> ReconSummary:
    """Plain SQL reconciliation. No AI here: the numbers must be exact."""
    counts = {}
    value = 0.0
    for cat, sql in tools.CATEGORY_SQL.items():
        res = db.select(f"WITH m AS ({sql}) SELECT count(*), coalesce(sum(value_pkr), 0) FROM m", (day,))
        counts[cat], v = res["rows"][0]
        value += abs(v)
    total = db.select("SELECT count(*) FROM recharges WHERE date(ts) = ?", (day,))["rows"][0][0]
    return ReconSummary(day=day, recharges=total,
                        matched=total - counts["missing_payment"] - counts["amount_mismatch"],
                        missing_payment=counts["missing_payment"], amount_mismatch=counts["amount_mismatch"],
                        duplicate_payment=counts["duplicate_payment"], value_at_risk_pkr=round(value, 2))


@activity.defn
async def call_claude(req: LLMRequest) -> LLMResponse:
    """One Claude turn. Temporal retries this activity on network errors and rate limits."""
    import anthropic

    client = anthropic.AsyncAnthropic(max_retries=0)  # Temporal owns retries
    try:
        response = await client.messages.create(
            model=MODEL,
            max_tokens=16000,
            system=req.system,
            messages=req.messages,
            tools=req.tools,
            output_config={"effort": "medium"},
        )
    except anthropic.BadRequestError as e:  # retrying the same request will not help
        raise ApplicationError(str(e), non_retryable=True) from e
    return LLMResponse(stop_reason=response.stop_reason,
                       content=[b.model_dump(mode="json", exclude_none=True) for b in response.content])


@activity.defn
async def run_tool(call: ToolCall) -> dict:
    """Run one agent tool. Bad input comes back as an error result for the model to fix, not a retry."""
    try:
        if call.name == "mismatch_breakdown":
            return {"ok": True, "result": tools.mismatch_breakdown(call.day, **call.input)}
        if call.name == "run_sql":
            return {"ok": True, "result": tools.run_sql(call.input["sql"])}
        return {"ok": False, "error": f"unknown tool {call.name}"}
    except Exception as e:  # sqlite errors, bad SQL, bad enum
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


@activity.defn
async def file_ticket(ticket: Ticket) -> str:
    """Stand-in for a ticketing system: writes the approved incident as JSON."""
    Path(TICKETS_DIR).mkdir(parents=True, exist_ok=True)
    path = Path(TICKETS_DIR) / f"{ticket.workflow_id}.json"
    path.write_text(json.dumps(asdict(ticket), indent=2))
    return str(path)
