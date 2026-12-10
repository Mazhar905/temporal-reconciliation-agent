# Temporal reconciliation agent

A daily revenue-assurance check for a mobile operator, built as a **durable AI agent**. A Temporal workflow reconciles recharges against gateway payments with plain SQL. When the numbers don't match, a Claude agent investigates with tools, writes an incident report, and waits for a person to approve it before a ticket is filed.

![Demo](assets/demo.png)

## Why I built this

At my last job I ran 50+ scheduled reconciliation reports for a telecom operator as Temporal workflows. The reports were good at saying *that* something didn't match. Working out *why* (which gateway, which hour, which channel) was still a person running queries by hand every morning. I wanted to see how an agent could do that first pass, while keeping what made the Temporal setup reliable: retries, no lost work when a worker restarts, and a human deciding what gets escalated.

## How it works

```mermaid
flowchart TD
    S[Start: recon-2026-12-01] --> R[Activity: reconcile<br/>plain SQL, exact counts]
    R -->|issues below threshold| C[Done: clean]
    R -->|issues found| L{Agent loop<br/>max 10 turns}
    L -->|activity| CL[call_claude<br/>retries with backoff]
    CL -->|tool_use| T[Activity: run_tool<br/>mismatch_breakdown / run_sql]
    T --> L
    CL -->|submit_report| W[Wait for signal<br/>approve / reject, 24h timeout]
    W -->|approve| F[Activity: file_ticket]
    W -->|reject or timeout| E[Done, nothing filed]
```

- **The numbers never come from the model.** `reconcile` is deterministic SQL: missing payments, amount mismatches and duplicate payments, plus the PKR at risk. The agent only explains them.
- **Each Claude turn and each tool call is its own activity.** Temporal stores every result in the workflow history. If the worker crashes on turn 6, a new worker replays turns 1 to 5 from history (no new API calls) and carries on. A test replays a finished run to check the workflow is deterministic.
- **Retries are Temporal's job.** The Claude client runs with `max_retries=0`; the activity has a retry policy with backoff, and a `400 Bad Request` is marked non-retryable.
- **Tools** (`recon/tools.py`): `mismatch_breakdown` (counts and PKR by gateway, channel or hour) and `run_sql` (one read-only SELECT, max 50 rows, on a `mode=ro` connection with an authorizer). Bad SQL comes back as a `tool_result` with `is_error: true`, so the model can fix it.
- **Structured report.** The agent ends by calling `submit_report` (a strict JSON schema: severity, headline, findings, likely causes, recommended actions) instead of writing free text.
- **Human in the loop.** The workflow waits for an `approve` or `reject` signal, with a 24-hour timeout. A `status` query shows the stage, the summary, every tool call the agent made, and the report.

## The data (synthetic)

`python -m recon.generate` creates one day of fake recharges (6,000) and gateway payments in SQLite, with problems planted on purpose:

| Planted problem | Cases |
|---|---|
| JazzCashSim outage, 14:10 to 15:00, payments not recorded | 46 |
| Retailer channel on PayFast with 10 PKR wrongly deducted | 22 |
| CardHub retry bug creating duplicate payments | 8 |
| Random missing payments across the day | 10 |

The reconciliation finds exactly these counts (there's a test for that). A good investigation should point at the JazzCashSim outage window first.

## Setup

```bash
git clone https://github.com/Mazhar905/temporal-reconciliation-agent.git
cd temporal-reconciliation-agent
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env               # add ANTHROPIC_API_KEY
python -m recon.generate           # data/recon.db
```

Install the [Temporal CLI](https://docs.temporal.io/cli) and start a local server:

```bash
temporal server start-dev          # UI at http://localhost:8233
```

## Run it

```bash
python -m recon.worker                                   # terminal 1
python -m recon.cli start 2026-12-01                     # terminal 2
python -m recon.cli status recon-2026-12-01              # stage, tool calls, report
python -m recon.cli approve recon-2026-12-01 --by mazhar # files tickets/recon-2026-12-01.json

python -m recon.cli reconcile 2026-12-01                 # SQL check only, no Temporal or Claude
```

## Tests

```bash
pytest -q
```

8 tests, no API key needed. They run on Temporal's time-skipping test server, so the 24-hour approval timeout finishes in about a second. In the workflow tests, Claude is replaced by a scripted activity with the same name. That checks the orchestration (tool results sent back in one message, the error path, approve / reject / timeout, skipping the agent on a clean day, deterministic replay), not the quality of the model's investigation.

I haven't published a live run with Claude yet; that needs an API key.

## What I'd add next

- An eval: score live reports on whether they name the planted outage gateway and window.
- A schedule (Temporal Schedules) so it runs every morning on yesterday's data.
- A Slack or email message with approve/reject buttons that send the signal.

## License

MIT
