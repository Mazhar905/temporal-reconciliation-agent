"""Synthetic recharge and payment data with planted problems. Run: python -m recon.generate

Two systems that should agree:
  recharges - what the telecom charging system says was topped up
  payments  - what the payment gateways say was paid
Planted problems (so the agent has something real to find):
  - a 50-minute outage window on one gateway where payments were not recorded
  - a handful of amount mismatches on one channel
  - duplicate payments from a gateway retry bug
  - random noise: a few missing payments spread across the day
"""
import argparse
import random
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

SCHEMA = """
CREATE TABLE recharges (
    txn_id     TEXT PRIMARY KEY,
    msisdn     TEXT NOT NULL,          -- fake number
    amount_pkr REAL NOT NULL,
    channel    TEXT NOT NULL,          -- app | web | retailer
    gateway    TEXT NOT NULL,          -- which payment gateway handled it
    ts         TEXT NOT NULL           -- YYYY-MM-DD HH:MM:SS
);
CREATE TABLE payments (
    payment_ref TEXT PRIMARY KEY,
    txn_id      TEXT NOT NULL,          -- links to recharges.txn_id
    amount_pkr  REAL NOT NULL,
    gateway     TEXT NOT NULL,
    ts          TEXT NOT NULL
);
CREATE INDEX payments_txn ON payments(txn_id);
"""

GATEWAYS = ["PayFast", "EasyPaisaSim", "JazzCashSim", "CardHub"]
CHANNELS = ["app", "web", "retailer"]
AMOUNTS = [50, 100, 200, 300, 500, 1000, 2000]


def generate(path: str, day: str = "2026-12-01", n: int = 6000, seed: int = 11) -> dict:
    rng = random.Random(seed)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).unlink(missing_ok=True)
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    t0 = datetime.fromisoformat(day)
    outage_start, outage_end = t0.replace(hour=14, minute=10), t0.replace(hour=15, minute=0)
    recharges, payments = [], []
    planted = {"outage_missing": 0, "amount_mismatch": 0, "duplicate": 0, "random_missing": 0}
    for i in range(n):
        ts = t0 + timedelta(seconds=rng.randint(0, 86399))
        gw = rng.choices(GATEWAYS, weights=[35, 30, 25, 10])[0]
        ch = rng.choice(CHANNELS)
        amt = float(rng.choice(AMOUNTS))
        txn = f"TXN{i:06d}"
        recharges.append((txn, f"+92-3{rng.randint(10, 49)}-{rng.randint(1000000, 9999999)}", amt, ch, gw, ts.isoformat(" ")))
        pay_ts = (ts + timedelta(seconds=rng.randint(1, 20))).isoformat(" ")
        if gw == "JazzCashSim" and outage_start <= ts < outage_end:
            planted["outage_missing"] += 1
            continue
        if rng.random() < 0.002:
            planted["random_missing"] += 1
            continue
        pay_amt = amt
        if ch == "retailer" and gw == "PayFast" and rng.random() < 0.03:
            pay_amt = amt - 10.0  # retailer commission wrongly deducted
            planted["amount_mismatch"] += 1
        payments.append((f"PAY{i:06d}", txn, pay_amt, gw, pay_ts))
        if gw == "CardHub" and rng.random() < 0.02:
            payments.append((f"PAY{i:06d}-R", txn, pay_amt, gw, pay_ts))
            planted["duplicate"] += 1
    conn.executemany("INSERT INTO recharges VALUES (?,?,?,?,?,?)", recharges)
    conn.executemany("INSERT INTO payments VALUES (?,?,?,?,?)", payments)
    conn.commit()
    conn.close()
    return {"recharges": len(recharges), "payments": len(payments), "planted": planted}


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--out", default="data/recon.db")
    p.add_argument("--day", default="2026-12-01")
    a = p.parse_args()
    print(generate(a.out, a.day))
