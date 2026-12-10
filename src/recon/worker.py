"""Run a worker: python -m recon.worker  (needs a Temporal server, e.g. `temporal server start-dev`)"""
import asyncio
import os

from dotenv import load_dotenv
from temporalio.client import Client
from temporalio.worker import Worker

from .activities import call_claude, file_ticket, reconcile, run_tool
from .shared import TASK_QUEUE
from .workflows import ReconciliationWorkflow


async def main() -> None:
    load_dotenv()
    client = await Client.connect(os.getenv("TEMPORAL_ADDRESS", "localhost:7233"))
    worker = Worker(client, task_queue=TASK_QUEUE, workflows=[ReconciliationWorkflow],
                    activities=[reconcile, call_claude, run_tool, file_ticket])
    print(f"Worker listening on task queue '{TASK_QUEUE}'")
    await worker.run()


if __name__ == "__main__":
    asyncio.run(main())
