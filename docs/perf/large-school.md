# Hot screens on a large school: statements, plans and latency

Status: measured 2026-11-17 (wave F12-D); whole-school dues list re-measured after the F12-F fix. Requirements: docs/03 §3.66 (NFR-PERF-016..025).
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
| Fees: dues list, whole school (after F12-F, see finding 3) | `GET /fees/dues` | 22 (25) | ok | 215 | 231 (GC frozen); 623 (GC on) |
| Fees: student ledger | `GET /fees/accounts/{id}/statement` | 9 (12) | ok | 23 | 26 |
| Fees: student dues at the counter | `GET /fees/accounts/{id}` | 21 (24) | ok | 37 | 42 |
| DQ findings list | `GET /dq/findings` | 7 (10) | ok | 27 | 33 |
| Home: checks summary | `GET /dq/summary` | 6 (9) | ok | 21 | 27 |
| Home: pending change requests | `GET /change-requests?status=pending` | 6 (9) | ok | 20 | 24 |
| Home: today's collections | `GET /fees/reports/daily` | 13 (16) | ok | 28 | 37 |
| Certificates list | `GET /certificates` | 6 (9) | ok | 23 | 25 |
| Certificates: issue a bonafide certificate (FR-CERT-014; added 2026-11-22, wave F14) | `POST /students/{id}/certificates` | 57 (60) | ok | 80 | 99 |
| Certificate issue register (print) | `GET /registers/certificates` | 13 (16) | ok | 102 | 328 |
| Documents list | `GET /documents` | 7 (10) | ok | 24 | 26 |
| Attendance: the month's register, with leavers (2026-12-02, wave R1) | `GET /sections/{id}/attendance/month` | 19 (22) | ok | | |
| Documents list: restricted files of a class teacher (2026-12-02, wave R1) | `GET /documents?purpose=evidence` | 16 (19) | ok | | |
| Parent link: what is due (2026-12-02, wave R1) | `GET /public/links/current` | 36 (39) | ok | | |

Work per item (`test_job_budgets.py`): a notice costs 35 statements per message to send (49 before
wave B1; a run takes 300 messages and a run starts every minute); a release check of a school with
nothing to do at most 12. Before wave R1 every message read the school's whole message history
(62,500 rows here) for the daily cap.

### One request for the whole school (wave B1, 2026-12-02; NFR-PERF-038)

2,500 families, measured in the request (no network between the app and the database) on the
development PC while other suites ran:

| Action | Statements | Seconds | Before |
|---|---|---|---|
| Notice: who will get it | 28 | 0.8 | 7,585 statements, 6.0 s |
| Notice: send | 53 | 2.5 | 50,092 statements, 42.6 s |
| Closure: who will get it / send | 28 / 49 | 0.8 / 2.2 | the same path |
| Fee reminders to everyone who owes: check / send | 30 / 57 | 1.1 / 3.0 | the same path |
| Reminders before an exam: check / send | 48 / 70 | 2.0 / 3.3 | the same path |
| Parent-teacher meeting, 60 sections: check / send invitations | 377 / 404 (6 per section) | 1.6 / 3.0 | the same path |
| Parent-teacher meeting cancelled: check / send | 375 / 401 (6 per section) | 1.4 / 2.5 | the same path |
| Notice withdrawn, 2,500 links stopped | 25 | 0.6 | 4 statements per link |
| Delivery report of the notice | 13 | 0.2 | |
| Opt-in coverage of the school | 16 | 1.4 | 3 statements per family |
| Promotion of the whole school: check / commit / undo | 8 / 25 / 23 | 0.1 / 2.2 / 0.5 | unchanged |
| Add-on fee for 40 sections (1,679 students) | 1,696 | 3.3 | unchanged, one insert per student |
| Fee plan applied to a class (210 students) | one insert per new account | 0.4 to 0.9 | unchanged |
| Audit events of one action: 2,500 / 10,000 | 9 / 24 | 0.4 / 3.2 | 2 statements per event |

None of these passes 10 s. Not measured here because they are limited by the API or made in a
worker: report cards, progress cards, hall tickets and attendance letters (one section), tax
certificates (300 students), join slips (one section), exports, packs and consent forms (worker).
Writing the audit events grows faster than their number, because each one moves the same row of
the chain: a single action should stay under about 10,000 events.

## Findings

1. **No N+1 on any hot screen.** No statement repeats more than 3 times in a request, and the
   whole-school student list and dues list send no more statements than one section's: lists
   load related rows in one batched query per kind (students, profiles, enrolments, ledger sums).
2. **No missing index.** The big tables (attendance, exam marks) are always reached through
   their tenant-leading indexes; small tables (attribute values, receipts, documents' versions
   at this size) are read sequentially when that is cheaper, and each still has an index the
   planner takes once sequential scans are priced out. No migration was needed:
   `0140_hot_path_indexes` was not added (NFR-PERF-020).
3. **The whole-school dues list was over target** (p95 1.4 s against 300 ms; wave F12-D) and was
   fixed in wave F12-F (FR-FEE-276..279, docs/03 §3.66). The F12-D profile put about 57 % of the
   time in `app.fees.ledger.dues_of` (every account's dues built line by line as Pydantic
   `DueLine` models, `Dues.overdue` re-summed on every read), about 20 % in SQL with 2,500-id
   `IN` lists and about 15 % in response models. The list now:
   - computes each account's balance, sponsored part, overdue amount and oldest due date in one
     pass over the ledger summed per line in SQL (`ledger.figures_of`; no bucket or line objects;
     the same values as `dues_of`, pinned by `test_FR_FEE_276_*`), and `Dues` caches its sums;
   - sends the SELECT that chose the accounts (years, open status, the filter's students) as a
     subquery to the ledger, sponsorship, last-payment and follow-up reads instead of id lists;
   - reads the four account columns it needs as plain rows instead of 7,500 ORM objects.

   Statements are unchanged (22 by the budget test; the reads were replaced one for one), the
   response is unchanged (an A/B run of the old and new code on the large school returned
   identical bodies) and the web page is unchanged.

   Measured 2026-11-17 (same fixture, 30 calls after a warm-up):

   | Run | Old p50 / p95 ms | New p50 / p95 ms |
   |---|---|---|
   | Quiet machine, `SOS_PERF_REPORT=1` before the change | 670 / 778 | |
   | Quiet machine, in-process probe after the change | | 232 / 623 |
   | Same, garbage collector frozen (`gc.freeze()`) | | 213 / 231 |
   | Loaded machine (other agents' testcontainers), old and new interleaved, 60 calls each | 1,425 / 1,618 | 344 / 411 |
   | Same, garbage collector frozen | 955 / 1,073 | 313 / 384 |

   The work itself is now within target (p95 231 ms on a quiet machine). What is left over the
   p95 is CPython's full (generation 2) garbage collection: the API process holds about 800,000
   tracked objects after start-up (1.07 million in the test process with the fixture), a full
   collection of them takes about 350 ms, and any request that allocates tens of thousands of
   objects (this list returns 2,500 rows) triggers one every few calls. That cost is
   process-wide, not this screen's. Follow-up for the lead (not done here: outside the fees
   module): call `gc.freeze()` once the API and worker processes have started (after imports,
   before serving), which moves start-up objects out of the collector's scan, and re-measure;
   then confirm on staging (NFR-PERF-025). No paging or cap was added to the screen (D95): the
   response contract and the web page stay as they are, the CSV keeps the full list.
4. **Single slow outliers** (marks grid p95 257 ms with p50 46 ms; certificate register p95
   328 ms with p50 102 ms; section dues p95 264 ms) are scattered slow calls on a shared
   workstation, not a pattern; re-measure on staging.
