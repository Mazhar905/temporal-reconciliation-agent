"""The workflow: reconcile -> (if needed) agent investigation -> wait for a human -> file ticket.

Every step is durable. If the worker crashes halfway through the investigation, Temporal
replays the finished activity results from history and the agent continues from the same turn,
without paying for the same Claude calls again.
"""
import asyncio
import json
from dataclasses import dataclass
from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from .activities import call_claude, file_ticket, reconcile, run_tool
    from .shared import LLMRequest, ReconSummary, Report, Ticket, ToolCall
    from .tools import TOOL_SPECS

SYSTEM = """You are a revenue assurance analyst at a mobile operator. Each day, recharges in the
charging system are reconciled against payments reported by the payment gateways. You get the
day's summary and must find out where the problems cluster and what most likely caused them.

Work like an analyst: break the problems down by gateway, channel and hour, then check your idea
with a specific query. Use exact numbers from tool results; never make numbers up. When you are
done, call submit_report once. Keep findings short and concrete (who, when, how many, how much PKR)."""

LLM_RETRY = RetryPolicy(initial_interval=timedelta(seconds=2), backoff_coefficient=2.0,
                        maximum_interval=timedelta(minutes=1), maximum_attempts=6)


@dataclass
class ReconInput:
    day: str
    issue_threshold: int = 10        # below this, no investigation is needed
    max_agent_turns: int = 10
    approval_timeout_hours: int = 24


@workflow.defn
class ReconciliationWorkflow:
    def __init__(self) -> None:
        self.stage = "starting"
        self.summary: ReconSummary | None = None
        self.report: Report | None = None
        self.decision: str | None = None
        self.reviewer: str = ""
        self.tool_calls: list[str] = []

    # ---- human in the loop -------------------------------------------------------------
    @workflow.signal
    def approve(self, reviewer: str) -> None:
        self.decision, self.reviewer = "approved", reviewer

    @workflow.signal
    def reject(self, reviewer: str) -> None:
        self.decision, self.reviewer = "rejected", reviewer

    @workflow.query
    def status(self) -> dict:
        return {"stage": self.stage, "summary": self.summary, "report": self.report,
                "tool_calls": self.tool_calls, "decision": self.decision}

    # ---- main flow ---------------------------------------------------------------------
    @workflow.run
    async def run(self, inp: ReconInput) -> dict:
        self.stage = "reconciling"
        self.summary = await workflow.execute_activity(
            reconcile, inp.day, start_to_close_timeout=timedelta(minutes=5))

        if self.summary.issues < inp.issue_threshold:
            self.stage = "done: clean"
            return {"stage": self.stage, "summary": self.summary}

        self.stage = "investigating"
        self.report = await self._investigate(inp)

        self.stage = "waiting for approval"
        try:
            await workflow.wait_condition(
                lambda: self.decision is not None, timeout=timedelta(hours=inp.approval_timeout_hours),
                timeout_summary="approval")
        except asyncio.TimeoutError:
            self.stage = "done: approval timed out"
            return {"stage": self.stage, "summary": self.summary, "report": self.report}
        if self.decision == "rejected":
            self.stage = f"done: rejected by {self.reviewer}"
            return {"stage": self.stage, "summary": self.summary, "report": self.report}

        self.stage = "filing ticket"
        path = await workflow.execute_activity(
            file_ticket, Ticket(workflow.info().workflow_id, self.summary, self.report, self.reviewer),
            start_to_close_timeout=timedelta(seconds=30))
        self.stage = f"done: ticket filed by {self.reviewer}"
        return {"stage": self.stage, "summary": self.summary, "report": self.report, "ticket": path}

    async def _investigate(self, inp: ReconInput) -> Report:
        """A tool-use loop. Each Claude turn and each tool call is its own activity."""
        s = self.summary
        messages: list[dict] = [{"role": "user", "content": (
            f"Reconciliation for {s.day}: {s.recharges} recharges, {s.missing_payment} with no payment, "
            f"{s.amount_mismatch} with a different amount, {s.duplicate_payment} paid more than once. "
            f"Value at risk: {s.value_at_risk_pkr} PKR. Investigate and submit a report.")}]

        for _ in range(inp.max_agent_turns):
            resp = await workflow.execute_activity(
                call_claude, LLMRequest(SYSTEM, messages, TOOL_SPECS),
                start_to_close_timeout=timedelta(minutes=5), retry_policy=LLM_RETRY)
            messages.append({"role": "assistant", "content": resp.content})
            if resp.stop_reason == "refusal":
                return Report(severity="medium", headline="Model declined; manual review needed")

            tool_uses = [b for b in resp.content if b.get("type") == "tool_use"]
            for b in tool_uses:
                if b["name"] == "submit_report":
                    return Report(**b["input"])
            if not tool_uses:
                text = " ".join(b.get("text", "") for b in resp.content if b.get("type") == "text")
                return Report(severity="medium", headline=text[:300] or "No report submitted")

            results = []
            for b in tool_uses:
                self.tool_calls.append(f"{b['name']}({json.dumps(b['input'])})")
                out = await workflow.execute_activity(
                    run_tool, ToolCall(b["name"], b["input"], inp.day), start_to_close_timeout=timedelta(minutes=1))
                results.append({"type": "tool_result", "tool_use_id": b["id"], "is_error": not out["ok"],
                                "content": json.dumps(out.get("result", out.get("error")))})
            messages.append({"role": "user", "content": results})  # all results in one message

        return Report(severity="medium", headline=f"Agent hit the {inp.max_agent_turns}-turn limit; manual review needed")
