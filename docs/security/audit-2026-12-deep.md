# Deep audit, December 2026 (D117): the ledger

Five waves of bug hunting with several agents in parallel. Each wave reads this file first, does not
report a false alarm again, does not report a fixed bug again, and hunts where this file says nobody
has looked yet.

| Field | Value |
|---|---|
| Base | `main` at 3d03970c (wave V1, D116); migration head 0158_v1_trial_reminders |
| Branch | `claude/deep-audit-2026-12` |
| Requirements | docs/03 §3.154 (wave 1) to §3.158 (wave 5), ids FR-DDA-101.., 201.., 301.., 401.., 501.. |
| Data | Synthetic only (`make seed-synthetic`, `make seed-demo`) |

## The owner's instructions during the run (2026-12-22)

- Commit every wave; **do not push** until the owner says so. (One push at the start was refused
  with 403, before this instruction.)
- Use several agents in parallel in every wave.
- After wave 5, run **five more waves** (6 to 10), one after another, without waiting for the
  owner. Their requirement ids are FR-DDA-601.. and so on, in docs/03 §3.159 to §3.163.

## Where this code has been audited before

Do not report these again; read the part for your area before you start.

- `docs/security/audit-2026-10-*.md` and `audit-2026-11-08-*.md`, `audit-2026-11-09-*.md`
  (about 35 reports; each has a "Verified clean" and an "Outside my area" list).
- docs/14 rows D96 to D116: waves Q1 to Q5, A1, A2, P1, R1, B1, Y1, N1, V1.
- docs/03 §3.133 to §3.149 (wave Q5, D115: 17 agents, FR-QA5-001..254) and §3.150 to §3.153
  (wave V1, D116).

## Not bugs, whatever they look like

- A behaviour an ADR, a D row, an owner decision or a requirement calls intended.
- The "Open product questions" in `docs/decisions-to-confirm.md` (the owner's, build nothing).
- FR-QA5-011: access that comes back when an expired time-limited role is removed. Leave it.
- Telugu hidden behind `SOS_TELUGU_ENABLED` (ADR-0036); no parent portal or parent writes
  (ADR-0046); own accounts and sign-in (ADR-0080); docs/14 D2, D10, D16 and A-10.
- No new modules, menu items or redesign (D114).

## The machine this audit runs on

A cloud container: 4 CPUs, 15 GB, Docker 29, uv 0.12.19, Node 22, Chromium 1243. Python PDF tests
run when `SOS_PDF_BROWSER=/opt/pw-browsers/chromium` is set. GitHub Actions does not start on this
repository (billing), so every check is run here.

## Waves

(One section per wave is added after it is merged.)
