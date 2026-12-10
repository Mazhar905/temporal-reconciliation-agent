import asyncio

from recon.activities import reconcile, run_tool
from recon.shared import ToolCall


def test_reconcile_finds_exactly_what_was_planted(recon_db):
    p = recon_db["planted"]
    s = asyncio.run(reconcile("2026-12-01"))
    assert s.recharges == 6000
    assert s.missing_payment == p["outage_missing"] + p["random_missing"]
    assert s.amount_mismatch == p["amount_mismatch"]
    assert s.duplicate_payment == p["duplicate"]


def test_breakdown_shows_the_outage_hour():
    out = asyncio.run(run_tool(ToolCall("mismatch_breakdown", {"category": "missing_payment", "group_by": "hour"}, "2026-12-01")))
    assert out["ok"] and out["result"]["rows"][0][0] == "14"


def test_bad_or_unsafe_sql_comes_back_as_tool_error():
    for sql in ("SELECT nope FROM recharges", "DELETE FROM payments", "SELECT 1; DROP TABLE payments"):
        out = asyncio.run(run_tool(ToolCall("run_sql", {"sql": sql}, "2026-12-01")))
        assert not out["ok"], sql
