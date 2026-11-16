# Hot screens on a large school: statements, plans and latency

Status: measured 2026-11-17 (wave F12-D). Requirements: docs/03 §3.66 (NFR-PERF-016..025).
Targets: NFR-PERF-001 (API read p95 ≤ 300 ms) and NFR-PERF-002 (API write p95 ≤ 800 ms).

## How this was measured

- **School.** The synthetic large school of `apps/api/tests/perf/large_school.py`: 3 academic
  years (2024-25 to 2026-27), 12 classes x 5 sections a year, 2,500 students (6,786 enrolments),
  120 staff, 1,476,860 attendance marks, 162,864 exam marks (4 exams a year x 6 subjects),
  2,500 fee accounts with 10,020 ledger entries and 20 receipts, 1,334 open DQ findings,
  875 certificates (issued and pending) and 1,500 documents. A second synthetic school of 1,200
  students shares the tables. Statistics fresh (`ANALYZE`). Synthetic data only.
- **Database.** PostgreSQL 16 + pgvector in a testcontainer (`pgvector/pgvector:0.8.7-pg16-bookworm`),
  Docker Desktop on WSL2, default settings.
- **Calls.** In process through the FastAPI app (TestClient, `app` role, RLS on, the real
  dependency chain with a fake principal), 30 calls per screen after one warm-up; no network
  hop, no TLS, no proxy. Numbers are therefore lower bounds for production and compare screens
  with each other; the staging load test (NFR-PERF-025) is the authority for the targets.
- **Machine.** The developer workstation (Windows 11, WSL2 Docker), shared with other
  containers while measuring. Re-run:
  `SOS_PERF_REPORT=1 uv run pytest apps/api/tests/perf/test_latency_report.py -s -p no:logging`.

## Results

Statements: the request's SQL statements counted by `query_budget.py` (what
`test_query_budgets.py` asserts against the budget in `hot_paths.py`, measurement + 3). Plans:
every SELECT checked by `test_hot_path_plans.py` (no sequential scan on a table of 50,000 rows
or more; an index path exists on every growing tenant table).

| Screen | Request | Statements (budget) | Plans | p50 ms | p95 ms |
|---|---|---|---|---|---|
| Students: list of a section | `GET /students?section_id=` | 7 (10) | ok | 24 | 31 |
| Students: whole school, first page | `GET /students` | 7 (10) | ok | 23 | 26 |
| Students: search by name | `POST /students/search` | 7 (10) | ok | 51 | 58 |
| Student profile | `GET /students/{id}` | 10 (13) | ok | 25 | 29 |
| Attendance entry: the day's register | `GET /sections/{id}/attendance` | 15 (18) | ok | 36 | 45 |
| Attendance entry: save the day (42 students) | `POST /sections/{id}/attendance` | 24 (27) | ok | 61 | 101 |
| Marks entry grid | `GET /sections/{id}/exams/{id}/marks` | 17 (20) | ok | 46 | 257 |
| Marks entry: save two subjects (84 papers) | `POST /sections/{id}/exams/{id}/marks` | 26 (29) | ok | 130 | 155 |
| Fees: dues list of a section | `GET /fees/dues?section_id=` | 26 (29) | ok | 56 | 264 |
| **Fees: dues list, whole school** | `GET /fees/dues` | 22 (25) | ok | **1,122** | **1,400** |
| Fees: student ledger | `GET /fees/accounts/{id}/statement` | 9 (12) | ok | 23 | 26 |
| Fees: student dues at the counter | `GET /fees/accounts/{id}` | 21 (24) | ok | 37 | 42 |
| DQ findings list | `GET /dq/findings` | 7 (10) | ok | 27 | 33 |
| Home: checks summary | `GET /dq/summary` | 6 (9) | ok | 21 | 27 |
| Home: pending change requests | `GET /change-requests?status=pending` | 6 (9) | ok | 20 | 24 |
| Home: today's collections | `GET /fees/reports/daily` | 13 (16) | ok | 28 | 37 |
| Certificates list | `GET /certificates` | 6 (9) | ok | 23 | 25 |
| Certificate issue register (print) | `GET /registers/certificates` | 13 (16) | ok | 102 | 328 |
| Documents list | `GET /documents` | 7 (10) | ok | 24 | 26 |

## Findings

1. **No N+1 on any hot screen.** No statement repeats more than 3 times in a request, and the
   whole-school student list and dues list send no more statements than one section's: lists
   load related rows in one batched query per kind (students, profiles, enrolments, ledger sums).
2. **No missing index.** The big tables (attendance, exam marks) are always reached through
   their tenant-leading indexes; small tables (attribute values, receipts, documents' versions
   at this size) are read sequentially when that is cheaper, and each still has an index the
   planner takes once sequential scans are priced out. No migration was needed:
   `0140_hot_path_indexes` was not added (NFR-PERF-020).
3. **The whole-school dues list is over target** (p95 1.4 s against 300 ms). Its statement count
   is flat and its plans are indexed; a profile of three calls (cProfile, 2026-11-17) puts about
   57 % of the time in `app.fees.ledger.dues_of` computing every one of the 2,500 accounts'
   dues in Python (`Dues.overdue` re-sums the instalment buckets each time it is read: 22,500
   reads, 67,500 generator passes; `_describe` 7,500 calls), about 20 % in SQL (the batched
   bucket sums with 2,500-id `IN` lists) and about 15 % building the response models. The
   section and class filters stay inside the target. Follow-up for the next wave (owner: fees):
   compute `overdue` once per account (cache it on the dues object), pass the account filter
   to SQL as a join on the year and section instead of a 2,500-id list, and page or cap the
   whole-school view (`limits.dues_max_rows`), keeping the full list in the CSV export.
4. **Single slow outliers** (marks grid p95 257 ms with p50 46 ms; certificate register p95
   328 ms with p50 102 ms; section dues p95 264 ms) are scattered slow calls on a shared
   workstation, not a pattern; re-measure on staging.
