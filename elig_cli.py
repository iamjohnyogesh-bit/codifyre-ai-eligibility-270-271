#!/usr/bin/env python3
"""Codifyre AI - Eligibility 270/271 CLI.

    python3 elig_cli.py build270 data/sample_requests.csv --out out/inquiry_270.edi
    python3 elig_cli.py parse271 data/sample_271.edi --out out --json out/e.json --html out/dashboard.html
"""

import argparse
import csv
import json
import os
import sys
from datetime import date, datetime

from eligibility import X12Error, aggregate, build_270, load_requests, parse_271

COLS = ["member_id", "name", "dob", "payer", "provider", "status", "plan_name", "group", "plan_begin", "plan_end",
        "deductible", "deductible_remaining", "oop_max", "oop_remaining", "copay", "coinsurance_pct", "network",
        "flags", "error_text"]
BEN_COLS = ["member_id", "name", "code", "type", "level", "services", "period", "amount", "percent", "network"]


def cmd_build(a):
    rows = load_requests(a.csv)
    sd = datetime.strptime(a.service_date, "%Y-%m-%d").date() if a.service_date else date.today()
    text = build_270(rows, sender_id=a.sender, receiver_id=a.receiver, service_type=a.service_type,
                     control=a.control, when=datetime.now().replace(microsecond=0), service_date=sd,
                     usage="P" if a.production else "T")
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as fh:
        fh.write(text)
    print(f"wrote {a.out}: {len(rows)} inquiries, {'production' if a.production else 'test'} interchange")
    return 0


def cmd_parse(a):
    with open(a.edi, encoding="utf-8", errors="replace") as fh:
        res = parse_271(fh.read())
    agg = aggregate(res["members"])
    print("=" * 66)
    print("ELIGIBILITY 271 RESULTS")
    print("=" * 66)
    print(f"Members     : {agg['members']}   active {agg['active']}   inactive {agg['inactive']}   rejected {agg['error']}")
    print(f"Active rate : {agg['active_rate']}%   out of network: {agg['out_of_network']}")
    print(f"Avg copay   : {agg['avg_copay']}   avg deductible remaining: {agg['avg_deductible_remaining']}")
    for w in res["warnings"]:
        print(f"WARNING: {w}")
    print()
    for m in res["members"]:
        extra = m["error_text"] or ", ".join(m["flags"])
        print(f"  {m['member_id']:<11} {m['name'][:18]:<18} {m['status']:<9} {m['plan_name'][:12]:<12} {extra}")
    if a.out:
        os.makedirs(a.out, exist_ok=True)
        with open(os.path.join(a.out, "coverage.csv"), "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=COLS)
            w.writeheader()
            for m in res["members"]:
                row = {k: m.get(k, "") for k in COLS}
                row["flags"] = "; ".join(m["flags"])
                w.writerow({k: ("" if v is None else v) for k, v in row.items()})
        with open(os.path.join(a.out, "benefits.csv"), "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=BEN_COLS)
            w.writeheader()
            for m in res["members"]:
                for b in m["benefits"]:
                    w.writerow({"member_id": m["member_id"], "name": m["name"],
                                **{k: ("" if b[k] is None else b[k]) for k in BEN_COLS[2:]}})
        print(f"\nwrote {a.out}/coverage.csv, {a.out}/benefits.csv")
    if a.json:
        os.makedirs(os.path.dirname(a.json) or ".", exist_ok=True)
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump({"summary": agg, **res}, fh, indent=2)
        print(f"wrote {a.json}")
    if a.html:
        from elig_dashboard import render
        os.makedirs(os.path.dirname(a.html) or ".", exist_ok=True)
        with open(a.html, "w", encoding="utf-8") as fh:
            fh.write(render(res, agg))
        print(f"wrote {a.html}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Build X12 270 eligibility inquiries and parse 271 responses.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build270", help="CSV of members -> X12 270 file")
    b.add_argument("csv")
    b.add_argument("--out", required=True)
    b.add_argument("--sender", default="CODIFYRE")
    b.add_argument("--receiver", default="CLEARINGHSE")
    b.add_argument("--service-type", default="30", help="EQ01 service type code (default 30 = health benefit plan coverage)")
    b.add_argument("--service-date", help="YYYY-MM-DD (default today)")
    b.add_argument("--control", type=int, default=1)
    b.add_argument("--production", action="store_true", help="mark interchange P instead of T (test)")
    p = sub.add_parser("parse271", help="X12 271 file -> coverage.csv, benefits.csv, JSON, HTML")
    p.add_argument("edi")
    p.add_argument("--out")
    p.add_argument("--json")
    p.add_argument("--html")
    a = ap.parse_args(argv)
    try:
        return cmd_build(a) if a.cmd == "build270" else cmd_parse(a)
    except (X12Error, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
