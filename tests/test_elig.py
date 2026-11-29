import csv
import os
import sys
import tempfile
import unittest
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import eligibility as el  # noqa: E402
import elig_cli  # noqa: E402
import elig_dashboard  # noqa: E402
import gen_sample  # noqa: E402
from x12 import X12Error, split_segments, validate_envelope  # noqa: E402

ISA = "ISA*00*          *00*          *ZZ*CLEARINGHSE    *ZZ*CODIFYRE       *261129*0900*^*00501*000000002*0*T*:~"


def wrap(body, count=None):
    st = ["ST*271*0001*005010X279A1"] + body
    n = len(st) + 1 if count is None else count
    segs = [ISA, "GS*HB*A*B*20261129*0900*2*X*005010X279A1"] + st + [f"SE*{n}*0001", "GE*1*2", "IEA*1*000000002"]
    return "\n".join(s if s.endswith("~") else s + "~" for s in segs)


def member(*eb):
    return ["HL*1**20*1", "NM1*PR*2*ACME*****PI*1", "HL*2*1*21*1", "NM1*1P*2*CLINIC*****XX*1234567893",
            "HL*3*2*22*0", "NM1*IL*1*DOE*JANE****MI*M1", "DMG*D8*19800102*F", "REF*6P*G1"] + list(eb)


class X12Tests(unittest.TestCase):
    def test_delimiters_and_segments(self):
        segs, es, comp, rep = split_segments(wrap(member("EB*1**30")))
        self.assertEqual((es, comp, rep), ("*", ":", "^"))
        self.assertEqual(segs[0][0], "ISA")

    def test_not_x12(self):
        with self.assertRaises(X12Error):
            split_segments("hello world")
        with self.assertRaises(X12Error):
            split_segments("ISA*short")

    def test_envelope_ok_and_bad_count(self):
        self.assertEqual(validate_envelope(split_segments(wrap(member("EB*1**30")))[0]), [])
        bad = validate_envelope(split_segments(wrap(member("EB*1**30"), count=99))[0])
        self.assertTrue(any("SE01" in p for p in bad))

    def test_crlf_and_trailing_whitespace(self):
        text = wrap(member("EB*1**30")).replace("\n", "\r\n") + "\r\n"
        self.assertEqual(len(el.parse_271(text)["members"]), 1)


class ParseTests(unittest.TestCase):
    def parse(self, *eb, extra=()):
        return el.parse_271(wrap(member(*eb) + list(extra)))["members"][0]

    def test_active_with_details(self):
        m = self.parse("EB*1**30**PPO Gold", "EB*C*IND*30**PPO Gold*23*1000.00*****Y",
                       "EB*C*IND*30**PPO Gold*29*250.00*****Y", "EB*G*IND*30**PPO Gold*23*4000.00*****Y",
                       "EB*B*IND*98^BY**PPO Gold*27*30.00*****Y", "EB*A*IND*30**PPO Gold***0.20****Y")
        self.assertEqual(m["status"], "active")
        self.assertEqual((m["deductible"], m["deductible_remaining"]), (1000.0, 250.0))
        self.assertEqual(m["oop_max"], 4000.0)
        self.assertEqual(m["copay"], 30.0)
        self.assertEqual(m["coinsurance_pct"], 20.0)
        self.assertEqual(m["plan_name"], "PPO Gold")
        self.assertEqual(m["network"], "Y")
        self.assertEqual(m["name"], "JANE DOE")
        self.assertEqual(m["dob"], "1980-01-02")
        self.assertEqual(m["group"], "G1")

    def test_inactive(self):
        m = self.parse("EB*6**30", extra=["DTP*347*D8*20261031"])
        self.assertEqual(m["status"], "inactive")
        self.assertIn("coverage inactive", m["flags"])
        self.assertEqual(m["plan_end"], "2026-10-31")

    def test_rejection(self):
        m = self.parse("AAA*N**75*C")
        self.assertEqual(m["status"], "error")
        self.assertIn("not found", m["error_text"])
        self.assertIn("rejected", m["flags"])

    def test_unknown_when_nothing(self):
        self.assertEqual(self.parse("MSG*HELLO")["status"], "unknown")

    def test_out_of_network_flag(self):
        m = self.parse("EB*1**30", "EB*C*IND*30**P*23*500.00*****N")
        self.assertEqual(m["network"], "N")
        self.assertIn("out of network", m["flags"])

    def test_family_deductible_not_preferred_over_individual(self):
        m = self.parse("EB*1**30", "EB*C*FAM*30**P*23*3000.00*****Y", "EB*C*IND*30**P*23*1000.00*****Y")
        self.assertEqual(m["deductible"], 1000.0)

    def test_copay_ignores_non_office_service(self):
        m = self.parse("EB*1**30", "EB*B*IND*86**P**250.00", "EB*B*IND*98**P**25.00")
        self.assertEqual(m["copay"], 25.0)

    def test_messages_and_repeated_service_types(self):
        m = self.parse("EB*B*IND*98^BY**P**20.00", extra=["MSG*PRIOR AUTH REQUIRED"])
        self.assertEqual(m["benefits"][0]["service_types"], ["98", "BY"])
        self.assertEqual(m["messages"], ["PRIOR AUTH REQUIRED"])

    def test_multiple_members_and_context(self):
        body = member("EB*1**30") + ["HL*4*2*22*0", "NM1*IL*1*ROE*RICK****MI*M2", "EB*6**30"]
        r = el.parse_271(wrap(body))
        self.assertEqual([m["member_id"] for m in r["members"]], ["M1", "M2"])
        self.assertEqual(r["members"][1]["payer"], "ACME")
        self.assertEqual(r["members"][1]["provider"], "CLINIC")

    def test_not_a_271(self):
        with self.assertRaises(X12Error):
            el.parse_271(wrap(member("EB*1**30")).replace("ST*271", "ST*835"))

    def test_aggregate(self):
        r = el.parse_271(wrap(member("EB*1**30") + ["HL*4*2*22*0", "NM1*IL*1*R*R****MI*M2", "AAA*N**72*C"]))
        a = el.aggregate(r["members"])
        self.assertEqual((a["members"], a["active"], a["error"], a["active_rate"]), (2, 1, 1, 50.0))

    def test_empty_aggregate(self):
        self.assertIsNone(el.aggregate([])["active_rate"])


class BuildTests(unittest.TestCase):
    def rows(self):
        return gen_sample.requests(6)

    def test_npi(self):
        self.assertTrue(el.npi_valid("1234567893"))
        self.assertFalse(el.npi_valid("1234567890"))
        self.assertFalse(el.npi_valid("12345"))

    def test_270_envelope_is_consistent(self):
        text = el.build_270(self.rows(), when=datetime(2026, 11, 29, 9, 0))
        segs = split_segments(text)[0]
        self.assertEqual(validate_envelope(segs), [])
        self.assertEqual(sum(1 for s in segs if s[0] == "EQ"), 6)
        self.assertEqual(len(segs[0]), 17)

    def test_isa_is_106_chars(self):
        first = el.build_270(self.rows()).split("\n")[0]
        self.assertEqual(len(first.rstrip("~")) + 1, 106)

    def test_hl_hierarchy(self):
        segs = split_segments(el.build_270(self.rows()))[0]
        hls = [s for s in segs if s[0] == "HL"]
        ids = {s[1] for s in hls}
        self.assertEqual(len(ids), len(hls))
        for s in hls:
            if s[2]:
                self.assertIn(s[2], ids)

    def test_special_characters_stripped(self):
        r = self.rows()
        r[0]["last"] = "O*Brien~X"
        text = el.build_270(r)
        self.assertNotIn("O*Brien", text)
        self.assertIn("OBRIEN", text)
        self.assertEqual(validate_envelope(split_segments(text)[0]), [])

    def test_group_by_payer(self):
        segs = split_segments(el.build_270(self.rows()))[0]
        self.assertEqual(sum(1 for s in segs if s[0] == "NM1" and s[1] == "PR"), 4)

    def write_csv(self, rows):
        fh = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, newline="", encoding="utf-8")
        w = csv.DictWriter(fh, fieldnames=el.REQ_COLS)
        w.writeheader()
        w.writerows(rows)
        fh.close()
        return fh.name

    def test_load_requests_errors(self):
        r = self.rows()
        r[1]["dob"] = "01/02/1990"
        r[2]["provider_npi"] = "1234567890"
        r[3]["member_id"] = ""
        with self.assertRaises(X12Error) as cm:
            el.load_requests(self.write_csv(r))
        msg = str(cm.exception)
        for part in ("row 3", "row 4", "row 5", "NPI", "dob"):
            self.assertIn(part, msg)

    def test_load_requests_ok(self):
        self.assertEqual(len(el.load_requests(self.write_csv(self.rows()))), 6)


class EndToEndTests(unittest.TestCase):
    def test_sample_deterministic(self):
        r = gen_sample.requests()
        self.assertEqual(gen_sample.build_271(r), gen_sample.build_271(gen_sample.requests()))

    def test_sample_271_results(self):
        res = el.parse_271(gen_sample.build_271(gen_sample.requests()))
        self.assertEqual(res["warnings"], [])
        a = el.aggregate(res["members"])
        self.assertEqual(a["members"], 30)
        self.assertEqual(a["active"] + a["inactive"] + a["error"], 30)
        self.assertEqual(a["error"], 6)
        self.assertEqual(a["inactive"], 3)
        self.assertGreater(a["out_of_network"], 0)
        for m in res["members"]:
            if m["status"] == "active":
                self.assertIsNotNone(m["deductible"])
                self.assertLessEqual(m["deductible_remaining"], m["deductible"])

    def test_cli_roundtrip(self):
        d = tempfile.mkdtemp()
        reqs = os.path.join(d, "r.csv")
        with open(reqs, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=el.REQ_COLS)
            w.writeheader()
            w.writerows(gen_sample.requests(5))
        self.assertEqual(elig_cli.main(["build270", reqs, "--out", os.path.join(d, "i.edi")]), 0)
        self.assertEqual(elig_cli.main(["build270", reqs, "--out", os.path.join(d, "i2.edi"), "--production"]), 0)
        with open(os.path.join(d, "i2.edi")) as fh:
            self.assertTrue(fh.readline().rstrip("\n").endswith("*P*:~"))
        edi = os.path.join(d, "r.edi")
        open(edi, "w").write(gen_sample.build_271(gen_sample.requests()))
        code = elig_cli.main(["parse271", edi, "--out", d, "--json", os.path.join(d, "e.json"),
                              "--html", os.path.join(d, "d.html")])
        self.assertEqual(code, 0)
        html_text = open(os.path.join(d, "d.html"), encoding="utf-8").read()
        for needle in ("theme-toggle", "Codifyre AI", "localStorage", "W"):
            self.assertIn(needle, html_text)
        with open(os.path.join(d, "coverage.csv"), newline="") as fh:
            self.assertEqual(len(list(csv.DictReader(fh))), 30)
        with open(os.path.join(d, "benefits.csv"), newline="") as fh:
            self.assertGreater(len(list(csv.DictReader(fh))), 30)

    def test_cli_errors(self):
        self.assertEqual(elig_cli.main(["parse271", "/nonexistent.edi"]), 2)
        bad = tempfile.NamedTemporaryFile("w", suffix=".edi", delete=False)
        bad.write("not x12")
        bad.close()
        self.assertEqual(elig_cli.main(["parse271", bad.name]), 2)

    def test_dashboard_escapes(self):
        body = member("EB*1**30")
        text = wrap(body).replace("DOE", "<b>X</b>")
        res = el.parse_271(text)
        out = elig_dashboard.render(res, el.aggregate(res["members"]))
        self.assertNotIn("<b>X</b>", out)


if __name__ == "__main__":
    unittest.main()
