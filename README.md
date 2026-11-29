# Codifyre AI - Eligibility 270/271

> Build X12 270 eligibility inquiries from a CSV and turn 271 responses into clean coverage, benefit and cost-sharing tables, with a dashboard. Zero dependencies.

**Codifyre AI** builds practical open-source tooling. Day 6 of the daily build series, after the [prior auth tracker](https://github.com/iamjohnyogesh-bit/codifyre-ai-prior-auth-tracker), [AR aging report](https://github.com/iamjohnyogesh-bit/codifyre-ai-ar-aging-report), [ERA 835 parser](https://github.com/iamjohnyogesh-bit/codifyre-ai-era-835-parser), [claim scrubber](https://github.com/iamjohnyogesh-bit/codifyre-ai-clean-claim-scrubber) and [denial analytics](https://github.com/iamjohnyogesh-bit/codifyre-ai-denial-management-analytics). Day 6 answers: is this patient covered, and what will they owe?

## What it does

**`build270`** reads a CSV of members and writes a HIPAA 5010 (005010X279A1) 270 file: one inquiry per row, grouped by payer and provider, with a valid ISA/GS/ST envelope, correct SE segment count and matching control numbers. Rows are validated first (NPI check digit, date format, gender, empty fields) and every bad row is reported together.

**`parse271`** reads a 271 and produces one record per subscriber or dependent:

- coverage status: `active`, `inactive`, `error` (AAA rejection) or `unknown`
- plan name, group number, plan begin and end dates
- deductible (total and remaining), out-of-pocket max, office-visit copay, coinsurance %
- network flag and flags such as `coverage inactive`, `rejected`, `out of network`, `deductible mostly unmet`
- AAA rejection codes translated to plain reasons (for example 75: Subscriber/insured not found)
- every EB benefit line decoded (benefit type, level, service types, period, amount, percent)
- envelope checks: SE count, control number matches, missing trailer

Outputs: console summary, `coverage.csv`, `benefits.csv`, JSON, and an HTML dashboard (dark default, light toggle remembered per visitor).

## Quickstart

```bash
python3 gen_sample.py                                   # synthetic requests, 270 and 271 in data/
python3 elig_cli.py build270 data/sample_requests.csv --out out/inquiry_270.edi
python3 elig_cli.py parse271 data/sample_271.edi --out out --json out/eligibility.json --html out/dashboard.html
python3 -m unittest discover -s tests -v                # 29 tests
```

## Request CSV

Required columns: `payer_name, payer_id, provider_npi, provider_name, member_id, last, first, dob, gender`. Optional: `service_type` per row (default `30`, health benefit plan coverage). `dob` is `YYYY-MM-DD`, `gender` is M, F or U.

`build270` options: `--service-date`, `--service-type`, `--sender`, `--receiver`, `--control`, and `--production` (interchanges are marked T for test unless you pass it).

## Sample output

```
Members     : 30   active 21   inactive 3   rejected 6
Active rate : 70.0%   out of network: 3
Avg copay   : 33.12   avg deductible remaining: 804.76

  W114206291  AVERY RIVERA   error  71: Patient birth date does not match that for the patient on the database
  W258512514  ALEX HAYES     error  75: Subscriber/insured not found
  W820487146  ALEX PATEL     inactive  coverage inactive
```

## Layout

```
x12.py            delimiter detection, segment splitting, envelope validation
eligibility.py    270 builder, 271 parser, benefit summarizing, code tables
elig_cli.py       build270 and parse271 commands, CSV/JSON exports
elig_dashboard.py HTML dashboard with dark/light toggle
gen_sample.py     deterministic synthetic requests, 270 and 271
tests/            29 unit tests
data/             sample_requests.csv, sample_270.edi, sample_271.edi
```

## Scope and limits

Covers the common 271 patterns (EB, AAA, DMG, DTP, REF, MSG, NM1 loops). Payers vary in how they send benefit detail, so check `benefits.csv` for anything the summary columns do not capture. The code tables are a practical subset of the X12 code lists, not the full lists. Sending a 270 needs a clearinghouse or payer connection, which this tool does not provide.

## Data and privacy

The sample data is synthetic. Real 270/271 files contain PHI: keep them out of version control (`out/` is git-ignored) and handle them under your HIPAA obligations.

## License

MIT. Copyright (c) 2026 Yogesh Ramasubbu.

Built by Codifyre AI.
