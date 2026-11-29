#!/usr/bin/env python3
"""Deterministic synthetic eligibility data: a request CSV, its 270, and a matching 271 response.

No real people or member IDs. Writes data/sample_requests.csv, data/sample_270.edi, data/sample_271.edi.
"""

import csv
import os
import random
from datetime import datetime

from eligibility import build_270, npi_valid

WHEN = datetime(2026, 11, 29, 9, 0)
PAYERS = [("Aetna", "60054"), ("Cigna", "62308"), ("UnitedHealthcare", "87726"), ("Blue Cross", "00590")]
PLANS = ["PPO Gold", "HMO Select", "PPO Silver", "HDHP Bronze", "EPO Choice"]
FIRST = ["Alex", "Sam", "Jordan", "Taylor", "Casey", "Riley", "Morgan", "Jamie", "Drew", "Avery"]
LAST = ["Rivera", "Chen", "Patel", "Nguyen", "Brooks", "Hayes", "Singh", "Ortiz", "Reed", "Khan"]


def make_npi(base9):
    for check in range(10):
        n = f"{base9}{check}"
        if npi_valid(n):
            return n
    raise ValueError("unreachable")


PROVIDERS = [("Riverside Family Clinic", make_npi("123456789")), ("Lakeview Orthopedics", make_npi("987654321"))]


def requests(n=30, seed=2911):
    rnd = random.Random(seed)
    rows = []
    for k in range(n):
        pn, pid = PAYERS[k % len(PAYERS)]
        prov, npi = PROVIDERS[k % 2]
        rows.append({"payer_name": pn, "payer_id": pid, "provider_npi": npi, "provider_name": prov,
                     "member_id": f"W{rnd.randint(100000000, 999999999)}", "last": rnd.choice(LAST), "first": rnd.choice(FIRST),
                     "dob": f"{rnd.randint(1950, 2005)}-{rnd.randint(1, 12):02d}-{rnd.randint(1, 28):02d}",
                     "gender": rnd.choice("MF")})
    return rows


def build_271(rows, seed=7):
    rnd = random.Random(seed)
    ctl = "000000002"
    segs = [f"ISA*00*          *00*          *ZZ*{'CLEARINGHSE':<15}*ZZ*{'CODIFYRE':<15}*{WHEN:%y%m%d}*{WHEN:%H%M}*^*00501*{ctl}*0*T*:",
            f"GS*HB*CLEARINGHSE*CODIFYRE*{WHEN:%Y%m%d}*{WHEN:%H%M}*2*X*005010X279A1"]
    body = ["ST*271*0001*005010X279A1", f"BHT*0022*11*{ctl}*{WHEN:%Y%m%d}*{WHEN:%H%M%S}"]
    hl = 0
    by_payer = {}
    for r in rows:
        by_payer.setdefault((r["payer_id"], r["payer_name"]), []).append(r)
    idx = 0
    for (pid, pname), group in by_payer.items():
        hl += 1
        phl = hl
        body += [f"HL*{hl}**20*1", f"NM1*PR*2*{pname.upper()}*****PI*{pid}"]
        by_prov = {}
        for r in group:
            by_prov.setdefault((r["provider_npi"], r["provider_name"]), []).append(r)
        for (npi, pn), mem in by_prov.items():
            hl += 1
            vhl = hl
            body += [f"HL*{hl}*{phl}*21*1", f"NM1*1P*2*{pn.upper()}*****XX*{npi}"]
            for r in mem:
                idx += 1
                hl += 1
                body += [f"HL*{hl}*{vhl}*22*0",
                         f"NM1*IL*1*{r['last'].upper()}*{r['first'].upper()}****MI*{r['member_id']}"]
                scenario = idx % 10
                if scenario == 9:      # member not found
                    body += ["AAA*N**75*C"]
                    continue
                if scenario == 8:      # DOB mismatch
                    body += ["AAA*N**71*C"]
                    continue
                body += [f"REF*6P*G{rnd.randint(10000, 99999)}", f"REF*18*{rnd.randint(1000, 9999)}*{rnd.choice(PLANS)}",
                         f"DMG*D8*{r['dob'].replace('-', '')}*{r['gender']}"]
                if scenario == 7:      # termed coverage
                    body += ["DTP*346*D8*20240101", "DTP*347*D8*20261031", "EB*6**30**" + rnd.choice(PLANS)]
                    continue
                plan = rnd.choice(PLANS)
                hdhp = "HDHP" in plan
                ded = rnd.choice([1500, 2500, 5000]) if hdhp else rnd.choice([250, 500, 1000])
                used = rnd.choice([0, 0, int(ded * 0.4), ded])
                oop = ded * rnd.choice([3, 4])
                net = "N" if scenario == 6 else "Y"
                body += ["DTP*346*D8*20260101", "DTP*347*D8*20261231",
                         f"EB*1**30**{plan}",
                         f"EB*C*IND*30**{plan}*23*{ded:.2f}*****{net}",
                         f"EB*C*IND*30**{plan}*29*{ded - used:.2f}*****{net}",
                         f"EB*G*IND*30**{plan}*23*{oop:.2f}*****{net}",
                         f"EB*G*IND*30**{plan}*29*{oop - used:.2f}*****{net}"]
                if not hdhp:
                    body += [f"EB*B*IND*98^BY**{plan}*27*{rnd.choice([20, 30, 40, 50])}.00*****{net}"]
                body += [f"EB*A*IND*30**{plan}***{rnd.choice(['0.10', '0.20', '0.30'])}****{net}"]
                if scenario == 5:
                    body += ["MSG*PRIOR AUTHORIZATION REQUIRED FOR MRI"]
    body.append(f"SE*{len(body) + 1}*0001")
    segs += body + ["GE*1*2", f"IEA*1*{ctl}"]
    return "~\n".join(segs) + "~\n"


def main():
    os.makedirs("data", exist_ok=True)
    rows = requests()
    with open("data/sample_requests.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    with open("data/sample_270.edi", "w", encoding="utf-8") as fh:
        fh.write(build_270(rows, when=WHEN))
    with open("data/sample_271.edi", "w", encoding="utf-8") as fh:
        fh.write(build_271(rows))
    print(f"wrote data/sample_requests.csv ({len(rows)} rows), data/sample_270.edi, data/sample_271.edi")


if __name__ == "__main__":
    main()
