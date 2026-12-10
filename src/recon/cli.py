"""Start, inspect and approve runs.

  python -m recon.cli reconcile 2026-12-01   # SQL only, no Temporal or Claude
  python -m recon.cli start 2026-12-01
  python -m recon.cli status recon-2026-12-01
  python -m recon.cli approve recon-2026-12-01 --by mazhar
  python -m recon.cli reject  recon-2026-12-01 --by mazhar
"""
import argparse
import asyncio
import json
import os

from temporalio.client import Client

from .shared import TASK_QUEUE
from .workflows import ReconciliationWorkflow, ReconInput


async def main() -> None:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start"); s.add_argument("day")
    r = sub.add_parser("reconcile", help="run only the SQL reconciliation, no Temporal or Claude"); r.add_argument("day")
    for name in ("status", "approve", "reject"):
        c = sub.add_parser(name); c.add_argument("workflow_id")
        if name != "status":
            c.add_argument("--by", required=True)
    a = p.parse_args()
    if a.cmd == "reconcile":
        from dataclasses import asdict

        from .activities import reconcile
        from .tools import mismatch_breakdown
        print(json.dumps(asdict(await reconcile(a.day)), indent=2))
        rows = mismatch_breakdown(a.day, "missing_payment", "gateway")["rows"]
        print("missing payments by gateway:", ", ".join(f"{g} {n}" for g, n, _ in rows))
        return
    client = await Client.connect(os.getenv("TEMPORAL_ADDRESS", "localhost:7233"))

    if a.cmd == "start":
        h = await client.start_workflow(ReconciliationWorkflow.run, ReconInput(day=a.day),
                                        id=f"recon-{a.day}", task_queue=TASK_QUEUE)
        print(f"Started {h.id}. Watch it at http://localhost:8233")
        return
    h = client.get_workflow_handle(a.workflow_id)
    if a.cmd == "status":
        print(json.dumps(await h.query(ReconciliationWorkflow.status), indent=2, default=str))
    elif a.cmd == "approve":
        await h.signal(ReconciliationWorkflow.approve, a.by); print("approved")
    else:
        await h.signal(ReconciliationWorkflow.reject, a.by); print("rejected")


if __name__ == "__main__":
    asyncio.run(main())
