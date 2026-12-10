"""Workflow tests on Temporal's time-skipping test server. Claude is replaced by a scripted activity
with the same name, so these tests check orchestration, not model quality."""
import asyncio
import json
import uuid

import pytest
from temporalio import activity
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from recon import activities
from recon.activities import file_ticket, reconcile, run_tool
from recon.shared import TASK_QUEUE, LLMRequest, LLMResponse
from recon.workflows import ReconciliationWorkflow, ReconInput

SCRIPT = [
    [{"type": "text", "text": "Let me look at missing payments by hour."},
     {"type": "tool_use", "id": "t1", "name": "mismatch_breakdown",
      "input": {"category": "missing_payment", "group_by": "hour"}}],
    [{"type": "tool_use", "id": "t2", "name": "run_sql", "input": {"sql": "SELECT nope FROM recharges"}}],
    [{"type": "tool_use", "id": "t3", "name": "submit_report", "input": {
        "severity": "high", "headline": "JazzCashSim outage 14:10-15:00",
        "findings": ["46 recharges in hour 14 have no payment"], "likely_causes": ["gateway outage"],
        "recommended_actions": ["replay gateway callbacks"]}}],
]
seen_requests: list[LLMRequest] = []


@activity.defn(name="call_claude")
async def scripted_claude(req: LLMRequest) -> LLMResponse:
    seen_requests.append(req)
    turn = sum(1 for m in req.messages if m["role"] == "assistant")
    return LLMResponse(stop_reason="tool_use", content=SCRIPT[turn])


async def _run(inp: ReconInput, signal: str | None, tmp_path, monkeypatch):
    monkeypatch.setattr(activities, "TICKETS_DIR", str(tmp_path))
    seen_requests.clear()
    async with await WorkflowEnvironment.start_time_skipping() as env:
        async with Worker(env.client, task_queue=TASK_QUEUE, workflows=[ReconciliationWorkflow],
                          activities=[reconcile, scripted_claude, run_tool, file_ticket]):
            h = await env.client.start_workflow(ReconciliationWorkflow.run, inp, id=f"t-{uuid.uuid4()}",
                                                task_queue=TASK_QUEUE)
            if signal:
                with env.auto_time_skipping_disabled():
                  for _ in range(100):
                    if (await h.query(ReconciliationWorkflow.status))["stage"] == "waiting for approval":
                        break
                    await asyncio.sleep(0.1)
                  await (h.signal(ReconciliationWorkflow.approve, "mazhar") if signal == "approve"
                         else h.signal(ReconciliationWorkflow.reject, "mazhar"))
            return await h.result()


@pytest.mark.asyncio
async def test_approved_run_files_a_ticket(tmp_path, monkeypatch):
    result = await _run(ReconInput(day="2026-12-01"), "approve", tmp_path, monkeypatch)
    assert result["stage"] == "done: ticket filed by mazhar"
    ticket = json.loads(open(result["ticket"]).read())
    assert ticket["report"]["severity"] == "high" and ticket["summary"]["missing_payment"] == 56
    # tool results went back in one user message, and the bad SQL came back as an error
    last = seen_requests[-1].messages
    assert last[-1]["role"] == "user" and last[-1]["content"][0]["is_error"] is True
    assert last[2]["content"][0]["is_error"] is False


@pytest.mark.asyncio
async def test_rejected_run_files_nothing(tmp_path, monkeypatch):
    result = await _run(ReconInput(day="2026-12-01"), "reject", tmp_path, monkeypatch)
    assert result["stage"] == "done: rejected by mazhar"
    assert not list(tmp_path.iterdir())


@pytest.mark.asyncio
async def test_no_answer_in_24h_times_out(tmp_path, monkeypatch):
    # the time-skipping server jumps over the 24 hour wait
    result = await _run(ReconInput(day="2026-12-01"), None, tmp_path, monkeypatch)
    assert result["stage"] == "done: approval timed out"


@pytest.mark.asyncio
async def test_clean_day_skips_the_agent(tmp_path, monkeypatch):
    result = await _run(ReconInput(day="2026-12-01", issue_threshold=1000), None, tmp_path, monkeypatch)
    assert result["stage"] == "done: clean" and not seen_requests


@pytest.mark.asyncio
async def test_workflow_replays_deterministically(tmp_path, monkeypatch):
    """Replaying a finished run's history must give the same decisions. This is what lets a crashed
    worker pick up an investigation mid-way without calling Claude again."""
    from temporalio.worker import Replayer

    monkeypatch.setattr(activities, "TICKETS_DIR", str(tmp_path))
    async with await WorkflowEnvironment.start_time_skipping() as env:
        async with Worker(env.client, task_queue=TASK_QUEUE, workflows=[ReconciliationWorkflow],
                          activities=[reconcile, scripted_claude, run_tool, file_ticket]):
            h = await env.client.start_workflow(ReconciliationWorkflow.run, ReconInput(day="2026-12-01"),
                                                id=f"t-{uuid.uuid4()}", task_queue=TASK_QUEUE)
            await h.result()
            history = await h.fetch_history()
    await Replayer(workflows=[ReconciliationWorkflow]).replay_workflow(history)
