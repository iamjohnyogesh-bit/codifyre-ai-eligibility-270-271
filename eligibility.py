"""Codifyre AI - Eligibility 270 builder and 271 parser.

Builds HIPAA 5010 X12 270 eligibility inquiries from a CSV and parses 271
responses into one readable record per member: coverage status, plan, deductible
(total and remaining), copay, coinsurance, out-of-pocket maximum, network flag,
plan dates and any AAA rejection reason.
"""

import csv
from datetime import datetime

from x12 import X12Error, split_segments, validate_envelope

# EB01 eligibility or benefit information codes (subset used in practice)
EB01 = {"1": "Active coverage", "2": "Active - full risk capitation", "3": "Active - services capitated",
        "4": "Active - services capitated to primary care physician", "5": "Active - pending investigation",
        "6": "Inactive", "7": "Inactive - pending eligibility update", "8": "Inactive - pending investigation",
        "A": "Co-insurance", "B": "Co-payment", "C": "Deductible", "CB": "Coverage basis", "D": "Benefit description",
        "E": "Exclusions", "F": "Limitations", "G": "Out of pocket (stop loss)", "I": "Non-covered",
        "J": "Cost containment", "K": "Reserve", "L": "Primary care provider", "MC": "Managed care coordinator",
        "N": "Services restricted to following provider", "R": "Other or additional payor", "U": "Contact following entity",
        "V": "Cannot process", "W": "Other source of data", "X": "Health care facility", "Y": "Spend down"}
ACTIVE = {"1", "2", "3", "4", "5"}
INACTIVE = {"6", "7", "8"}
LEVEL = {"IND": "Individual", "FAM": "Family", "EMP": "Employee only", "ESP": "Employee and spouse",
         "ECH": "Employee and children", "CHD": "Children only", "SPC": "Spouse and children", "DEP": "Dependents only"}
SERVICE_TYPE = {"30": "Health benefit plan coverage", "1": "Medical care", "2": "Surgical", "3": "Consultation",
                "4": "Diagnostic X-ray", "5": "Diagnostic lab", "33": "Chiropractic", "35": "Dental care",
                "47": "Hospital", "48": "Hospital inpatient", "50": "Hospital outpatient", "53": "Hospital - ambulatory surgical",
                "86": "Emergency services", "88": "Pharmacy", "98": "Professional (physician) visit - office",
                "A7": "Psychiatric inpatient", "A8": "Psychiatric outpatient", "AL": "Vision (optometry)",
                "BY": "Physician visit - office: sick", "MH": "Mental health", "UC": "Urgent care", "PT": "Physical therapy"}
TIME_PERIOD = {"7": "Day", "13": "Term", "21": "Years", "22": "Service year", "23": "Calendar year", "24": "Year to date",
               "25": "Contract", "26": "Episode", "27": "Visit", "28": "Outcome", "29": "Remaining", "30": "Exceeded",
               "31": "Not exceeded", "32": "Lifetime", "33": "Lifetime remaining", "34": "Month", "35": "Week"}
AAA_REASON = {"15": "Required application data missing", "33": "Input errors", "35": "Out of network",
              "42": "Unable to respond at current time", "43": "Invalid/missing provider identification",
              "45": "Invalid/missing provider specialty", "47": "Invalid/missing provider state", "48": "Invalid/missing referring provider",
              "49": "Provider is not primary care physician", "51": "Provider not on file", "52": "Service dates not within provider plan enrollment",
              "56": "Inappropriate date", "57": "Invalid/missing date(s) of service", "58": "Invalid/missing date of birth",
              "60": "Date of birth follows date(s) of service", "61": "Date of death precedes date(s) of service",
              "62": "Date of service not within allowable inquiry period", "63": "Date of service in future",
              "71": "Patient birth date does not match that for the patient on the database", "72": "Invalid/missing subscriber/insured ID",
              "73": "Invalid/missing subscriber/insured name", "74": "Invalid/missing subscriber/insured gender code",
              "75": "Subscriber/insured not found", "76": "Duplicate subscriber/insured ID number", "77": "Subscriber found, patient not found",
              "78": "Subscriber/insured not in group/plan identified", "79": "Invalid participant identification",
              "98": "Experimental service or procedure", "T4": "Payer name or identifier missing"}


def fmt_date(v):
    v = (v or "").strip()
    if len(v) == 8 and v.isdigit():
        return f"{v[:4]}-{v[4:6]}-{v[6:]}"
    if len(v) == 17 and v[8] == "-":  # range CCYYMMDD-CCYYMMDD
        return fmt_date(v[:8]) + " to " + fmt_date(v[9:])
    return v


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def g(seg, i, default=""):
    return seg[i] if len(seg) > i and seg[i] != "" else default


def parse_271(text):
    """Parse a 271 interchange. Returns {'members': [...], 'warnings': [...], 'payer': str, 'provider': str}."""
    segs, es, comp, rep = split_segments(text)
    warnings = validate_envelope(segs)
    if not any(s[0] == "ST" and g(s, 1) == "271" for s in segs):
        raise X12Error("no ST*271 transaction found (is this a 271 file?)")
    payer = provider = ""
    members = []
    cur = None
    level = None
    for s in segs:
        tag = s[0]
        if tag == "HL":
            level = g(s, 3)
            if level in ("22", "23"):
                cur = {"loop": "subscriber" if level == "22" else "dependent", "member_id": "", "last": "", "first": "",
                       "dob": "", "gender": "", "group": "", "plan_number": "", "plan_name": "", "plan_dates": "",
                       "plan_begin": "", "plan_end": "", "errors": [], "benefits": [], "messages": [],
                       "payer": payer, "provider": provider}
                members.append(cur)
            else:
                cur = None
            continue
        if tag == "NM1":
            code = g(s, 1)
            name = (g(s, 3) + (" " + g(s, 4) if g(s, 4) else "")).strip() if g(s, 2) == "1" else g(s, 3)
            if code == "PR" and level == "20":
                payer = g(s, 3)
            elif code in ("1P", "FA", "80", "3L") and level == "21":
                provider = g(s, 3) + (" " + g(s, 4) if g(s, 4) else "")
                provider = provider.strip()
            elif code in ("IL", "03") and cur is not None:
                cur["last"], cur["first"] = g(s, 3), g(s, 4)
                if g(s, 8) in ("MI", "II", "ZZ"):
                    cur["member_id"] = g(s, 9)
            continue
        if cur is None:
            continue
        if tag == "DMG":
            cur["dob"] = fmt_date(g(s, 2))
            cur["gender"] = g(s, 3)
        elif tag == "REF":
            if g(s, 1) == "6P":
                cur["group"] = g(s, 2)
            elif g(s, 1) == "18":
                cur["plan_number"] = g(s, 2)
                if g(s, 3):
                    cur["plan_name"] = cur["plan_name"] or g(s, 3)
            elif g(s, 1) in ("1L", "IG") and not cur["group"]:
                cur["group"] = g(s, 2)
            elif g(s, 1) == "SY" and not cur["member_id"]:
                cur["member_id"] = g(s, 2)
        elif tag == "DTP":
            q = g(s, 1)
            if q == "346":
                cur["plan_begin"] = fmt_date(g(s, 3))
            elif q == "347":
                cur["plan_end"] = fmt_date(g(s, 3))
            elif q in ("291", "292"):
                cur["plan_dates"] = fmt_date(g(s, 3))
        elif tag == "AAA":
            code = g(s, 3)
            cur["errors"].append({"valid": g(s, 1), "code": code, "reason": AAA_REASON.get(code, "Reason code " + code),
                                  "action": g(s, 4)})
        elif tag == "MSG":
            cur["messages"].append(g(s, 1))
        elif tag == "EB":
            svc = [x for x in g(s, 3).split(rep) if x] if g(s, 3) else []
            b = {"code": g(s, 1), "type": EB01.get(g(s, 1), "Code " + g(s, 1)), "level": LEVEL.get(g(s, 2), g(s, 2)),
                 "service_types": svc,
                 "services": ", ".join(SERVICE_TYPE.get(x, x) for x in svc),
                 "insurance_type": g(s, 4), "plan_name": g(s, 5),
                 "period": TIME_PERIOD.get(g(s, 6), g(s, 6)), "period_code": g(s, 6),
                 "amount": _num(g(s, 7)), "percent": None if _num(g(s, 8)) is None else round(_num(g(s, 8)) * 100, 2),
                 "quantity_qualifier": g(s, 9), "quantity": _num(g(s, 10)), "network": g(s, 12)}
            if b["plan_name"] and not cur["plan_name"]:
                cur["plan_name"] = b["plan_name"]
            cur["benefits"].append(b)
    for m in members:
        summarize(m)
    if not members:
        warnings.append("no subscriber or dependent loops (HL level 22/23) found")
    return {"members": members, "warnings": warnings, "payer": payer, "provider": provider}


OFFICE = {"98", "BY", "BZ", "1", "30"}  # service types accepted for office-visit cost sharing


def _pick(benefits, code, period_codes=None, individual=True, office=False):
    best = None
    for b in benefits:
        if b["code"] != code:
            continue
        if period_codes is not None and b["period_code"] not in period_codes:
            continue
        if office and b["service_types"] and not (set(b["service_types"]) & OFFICE):
            continue
        score = 0
        if individual and b["level"] == "Individual":
            score += 2
        if b["network"] in ("Y", "W", ""):
            score += 1
        if b["service_types"] and "30" not in b["service_types"] and not office:
            score -= 1
        if best is None or score > best[0]:
            best = (score, b)
    return best[1] if best else None


def summarize(m):
    codes = {b["code"] for b in m["benefits"]}
    if m["errors"] and not (codes & (ACTIVE | INACTIVE)):
        m["status"] = "error"
    elif codes & ACTIVE:
        m["status"] = "active"
    elif codes & INACTIVE:
        m["status"] = "inactive"
    else:
        m["status"] = "unknown"
    ded = _pick(m["benefits"], "C", {"22", "23", "24", ""})
    ded_rem = _pick(m["benefits"], "C", {"29"})
    oop = _pick(m["benefits"], "G", {"22", "23", "24", ""})
    oop_rem = _pick(m["benefits"], "G", {"29"})
    cop = _pick(m["benefits"], "B", None, office=True)
    coi = _pick(m["benefits"], "A", None, office=True)
    m["deductible"] = ded["amount"] if ded else None
    m["deductible_remaining"] = ded_rem["amount"] if ded_rem else None
    m["oop_max"] = oop["amount"] if oop else None
    m["oop_remaining"] = oop_rem["amount"] if oop_rem else None
    m["copay"] = cop["amount"] if cop else None
    m["coinsurance_pct"] = coi["percent"] if coi else None
    nets = {b["network"] for b in m["benefits"] if b["network"]}
    m["network"] = "N" if "N" in nets else "Y" if "Y" in nets else "W" if "W" in nets else ""
    m["name"] = (m["first"] + " " + m["last"]).strip()
    m["error_text"] = "; ".join(f"{e['code']}: {e['reason']}" for e in m["errors"])
    flags = []
    if m["status"] == "inactive":
        flags.append("coverage inactive")
    if m["status"] == "error":
        flags.append("rejected")
    if m["status"] == "active":
        if m["deductible"] and m["deductible_remaining"] is not None and m["deductible_remaining"] >= m["deductible"] * 0.9:
            flags.append("deductible mostly unmet")
        if m["network"] == "N":
            flags.append("out of network")
    m["flags"] = flags
    return m


def aggregate(members):
    n = len(members)
    c = {"active": 0, "inactive": 0, "error": 0, "unknown": 0}
    for m in members:
        c[m["status"]] += 1
    act = [m for m in members if m["status"] == "active"]
    copays = [m["copay"] for m in act if m["copay"] is not None]
    rems = [m["deductible_remaining"] for m in act if m["deductible_remaining"] is not None]
    return {"members": n, **c,
            "active_rate": round(100.0 * c["active"] / n, 1) if n else None,
            "avg_copay": round(sum(copays) / len(copays), 2) if copays else None,
            "avg_deductible_remaining": round(sum(rems) / len(rems), 2) if rems else None,
            "out_of_network": sum(1 for m in act if m["network"] == "N")}


# ---------------------------------------------------------------- 270 builder

REQ_COLS = ["payer_name", "payer_id", "provider_npi", "provider_name", "member_id", "last", "first", "dob", "gender"]


def load_requests(path):
    with open(path, newline="", encoding="utf-8-sig") as fh:
        rd = csv.DictReader(fh)
        headers = [h.strip() for h in (rd.fieldnames or [])]
        missing = [c for c in REQ_COLS if c not in headers]
        if missing:
            raise X12Error("missing required column(s): " + ", ".join(missing))
        rows, errs = [], []
        for n, raw in enumerate(rd, start=2):
            r = {k.strip(): (v or "").strip() for k, v in raw.items() if k}
            problems = []
            for c in REQ_COLS:
                if not r.get(c):
                    problems.append(f"{c} is empty")
            if r.get("provider_npi") and not npi_valid(r["provider_npi"]):
                problems.append("provider_npi fails the NPI check digit")
            try:
                datetime.strptime(r.get("dob", ""), "%Y-%m-%d")
            except ValueError:
                problems.append("dob must be YYYY-MM-DD")
            if r.get("gender") and r["gender"].upper() not in ("M", "F", "U"):
                problems.append("gender must be M, F or U")
            if problems:
                errs.append(f"row {n}: " + ", ".join(problems))
            else:
                rows.append(r)
        if errs:
            raise X12Error("; ".join(errs))
    return rows


def npi_valid(npi):
    """NPI check digit: Luhn over '80840' + first nine digits."""
    if len(npi) != 10 or not npi.isdigit():
        return False
    digits = [int(c) for c in "80840" + npi]
    total = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def _clean(v):
    return "".join(ch for ch in str(v).upper() if ch not in "*~:^\r\n")


def build_270(rows, sender_id="CODIFYRE", receiver_id="CLEARINGHSE", service_type="30",
              control=1, when=None, service_date=None, usage="T"):
    """Build one 270 interchange containing one inquiry per CSV row (grouped by payer)."""
    when = when or datetime(2026, 11, 29, 9, 0)
    sdate = (service_date or when.date()).strftime("%Y%m%d")
    ctl = f"{control:09d}"
    segs = [f"ISA*00*          *00*          *ZZ*{sender_id:<15.15}*ZZ*{receiver_id:<15.15}*{when:%y%m%d}*{when:%H%M}*^*00501*{ctl}*0*{usage}*:",
            f"GS*HS*{sender_id[:15]}*{receiver_id[:15]}*{when:%Y%m%d}*{when:%H%M}*{control}*X*005010X279A1"]
    body = ["ST*270*0001*005010X279A1", f"BHT*0022*13*{ctl}*{when:%Y%m%d}*{when:%H%M%S}"]
    hl = 0
    by_payer = {}
    for r in rows:
        by_payer.setdefault((r["payer_id"], r["payer_name"]), []).append(r)
    for (pid, pname), group in by_payer.items():
        hl += 1
        payer_hl = hl
        body += [f"HL*{hl}**20*1", f"NM1*PR*2*{_clean(pname)}*****PI*{_clean(pid)}"]
        by_prov = {}
        for r in group:
            by_prov.setdefault((r["provider_npi"], r["provider_name"]), []).append(r)
        for (npi, pn), mem in by_prov.items():
            hl += 1
            prov_hl = hl
            body += [f"HL*{hl}*{payer_hl}*21*1", f"NM1*1P*2*{_clean(pn)}*****XX*{npi}"]
            for r in mem:
                hl += 1
                body += [f"HL*{hl}*{prov_hl}*22*0",
                         f"NM1*IL*1*{_clean(r['last'])}*{_clean(r['first'])}****MI*{_clean(r['member_id'])}",
                         f"DMG*D8*{r['dob'].replace('-', '')}*{r['gender'].upper()}",
                         f"DTP*291*D8*{sdate}",
                         f"EQ*{r.get('service_type') or service_type}"]
    body.append(f"SE*{len(body) + 1}*0001")
    segs += body
    segs += [f"GE*1*{control}", f"IEA*1*{ctl}"]
    return "~\n".join(segs) + "~\n"
