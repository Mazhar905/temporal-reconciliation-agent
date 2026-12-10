"""Tools the agent can call. Each call runs as its own Temporal activity."""
from . import db

TOOL_SPECS = [
    {
        "name": "mismatch_breakdown",
        "description": "Count reconciliation problems for the day, split by one dimension. "
                       "Use this first to see where problems cluster.",
        "input_schema": {
            "type": "object",
            "properties": {
                "category": {"type": "string", "enum": ["missing_payment", "amount_mismatch", "duplicate_payment"]},
                "group_by": {"type": "string", "enum": ["gateway", "channel", "hour"]},
            },
            "required": ["category", "group_by"],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "name": "run_sql",
        "description": "Run one read-only SQLite SELECT on the tables recharges(txn_id, msisdn, amount_pkr, channel, "
                       "gateway, ts) and payments(payment_ref, txn_id, amount_pkr, gateway, ts). ts is "
                       "'YYYY-MM-DD HH:MM:SS' text. At most 50 rows come back. Use it to check a specific idea.",
        "input_schema": {
            "type": "object",
            "properties": {"sql": {"type": "string"}},
            "required": ["sql"],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "name": "submit_report",
        "description": "Submit the final incident report. Call this once, when the investigation is done.",
        "input_schema": {
            "type": "object",
            "properties": {
                "severity": {"type": "string", "enum": ["low", "medium", "high"]},
                "headline": {"type": "string"},
                "findings": {"type": "array", "items": {"type": "string"}},
                "likely_causes": {"type": "array", "items": {"type": "string"}},
                "recommended_actions": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["severity", "headline", "findings", "likely_causes", "recommended_actions"],
            "additionalProperties": False,
        },
        "strict": True,
    },
]

# One SQL per category. Each yields rows of (txn_id, gateway, channel, ts, value_pkr) for the day.
CATEGORY_SQL = {
    "missing_payment": """
        SELECT r.txn_id, r.gateway, r.channel, r.ts, r.amount_pkr AS value_pkr
        FROM recharges r LEFT JOIN payments p ON p.txn_id = r.txn_id
        WHERE date(r.ts) = ? AND p.txn_id IS NULL""",
    "amount_mismatch": """
        SELECT r.txn_id, r.gateway, r.channel, r.ts, r.amount_pkr - p.amount_pkr AS value_pkr
        FROM recharges r JOIN payments p ON p.txn_id = r.txn_id
        WHERE date(r.ts) = ? AND p.amount_pkr <> r.amount_pkr""",
    "duplicate_payment": """
        SELECT r.txn_id, r.gateway, r.channel, r.ts, (count(*) - 1) * r.amount_pkr AS value_pkr
        FROM recharges r JOIN payments p ON p.txn_id = r.txn_id
        WHERE date(r.ts) = ? GROUP BY r.txn_id HAVING count(*) > 1""",
}

GROUP_EXPR = {"gateway": "gateway", "channel": "channel", "hour": "strftime('%H', ts)"}


def mismatch_breakdown(day: str, category: str, group_by: str) -> dict:
    if category not in CATEGORY_SQL or group_by not in GROUP_EXPR:
        raise ValueError("unknown category or group_by")
    sql = (f"WITH m AS ({CATEGORY_SQL[category]}) SELECT {GROUP_EXPR[group_by]} AS {group_by}, "
           f"count(*) AS cases, round(sum(value_pkr), 2) AS value_pkr FROM m GROUP BY 1 ORDER BY cases DESC")
    return db.select(sql, (day,))


def run_sql(sql: str) -> dict:
    return db.select(sql, max_rows=50)
