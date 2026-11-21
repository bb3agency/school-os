# ADR-0068: Committees register (statutory and board-required committees, versioned catalogue with composition hints, adults only, confidential proceedings as documents)

| Field | Value |
|---|---|
| Status | Accepted (lead, 2026-11-15; wave F8, PO to confirm). **Release gate: the privacy review below.** Built without a switch, like the rest of the compliance module (permission-gated, no student data); no school is told about it until the privacy review signs off |
| Date | 2026-11-15 |
| Deciders | Lead engineer |
| Amends / supersedes | Extends the compliance module (FC-01, FC-07, FC-09, FC-10). No change to the authorization model, [ADR-0013](ADR-0013-cross-tenant-access-and-platform-privilege-separation.md) (no definer function or policy) or [ADR-0048](ADR-0048-dpdp-processor-pack-and-data-principal-requests.md) (two more record classes, one more subject-report section) |

## Context

Schools must constitute and evidence several committees and inspectors ask for them every time (docs/research/2026-11-features/compliance-safety.md FC-05):

- the **Internal Committee** under the Sexual Harassment of Women at Workplace Act 2013 (s.4: a senior woman presiding, at least two staff members, one external member from an NGO, at least half women, a term of at most three years; s.21: an annual report to the employer and the District Officer) for every workplace with 10 or more workers;
- the **School Safety Committee** and child-protection arrangements (MoE Guidelines on School Safety and Security 2021; the POCSO Act names no school committee but puts reporting duties on every adult);
- the **School Managing Committee** (CBSE Affiliation Bye-Laws 2018) or the **School Management Committee** under RTE Act s.21 (government and aided schools: three quarters parents, half women);
- the **PTA** (CBSE Appendix IX asks for the SMC and PTA lists);
- **anti-bullying and anti-ragging** (CBSE guidelines of 2015) and **grievance redressal** (the Supreme Court's 2025 student wellbeing guidelines ask for an internal committee or designated authority).

Today the SMC and PTA lists are uploaded PDFs on the disclosure page and nothing records terms, meetings, minutes or whether a committee is properly made up. Committee rules differ by board and state and change; we could confirm the statutes (POSH, RTE) but not every circular.

## Decision

1. **In the compliance module, not a new module.** Tables `ops.committees`, `ops.committee_members` and `ops.committee_meetings` (migration `0123_committees`), code in `app/compliance/committees*.py`. The register shares the compliance reminder job, the catalogue pattern (`verified: false`, a source per kind), the disclosure and inspection-pack links and the offboarding owner; a new module would add import-linter contracts and a purge owner for no isolation gain (no student data, same users).
2. **Versioned catalogue `committees.yaml`, `verified: false`.** Kinds with label, boards, `confidential`, usual term, meetings a year (1, 2, 3, 4, 6, 12 or none), composition hints (`min_members`, `women_min`, `women_share_min`, `category_share_min`, per-role `min`/`max`/`woman`/`category`), a note, when it is compulsory, its own `source` and `verified`, and the Appendix IX items it backs. Circular numbers are never guessed: a kind without a confirmed circular says "source to confirm" and its numbers are marked as SchoolOS proposals. `other` is a committee the school names itself.
3. **Hints, never rules.** Composition gaps (e.g. "POSH IC needs an external member", "the presiding officer must be a woman", "at least half the members women", "three quarters parents") are shown as chips and on the inspection pack; nothing is refused because a committee is incomplete.
4. **Adults only, minimum data.** Staff are picked from the school's members (no typed name, no phone). Parents and external members are typed: name and role; a phone only if the school wants it, encrypted under the school's DEK (C3), shown only to `committees.manage` and erased when the member leaves or the committee is dissolved. "Is a woman" is asked only on kinds with a women rule. No student sits on a committee in this register (owner question 2).
5. **Confidential proceedings are documents.** Kinds marked `confidential` (POSH IC, child protection, anti-bullying, grievance) take minutes only as a document in Documents, which keeps its own access list; no typed minutes or action points are stored for them. For other kinds typed minutes are encrypted under the school's DEK; a full Aadhaar number typed by mistake is masked before it is stored and the screen says so; the form says never to type a student's name.
6. **Permissions.** `committees.read` (owner, principal, office admin, auditor) and `committees.manage` (owner, principal, office admin), school-wide; both `sensitive`.
7. **Reminders.** In the daily compliance job, in-app to `committees.manage`: the term ending (30, 7 and 0 days, then every 30 days once ended) and the next meeting (one interval after the latest meeting or the term start; 7 and 0 days, then every 14 days). The POSH annual report is a note only: its date is not confirmed.
8. **Links.** The disclosure draft shows the active committee behind the `smc_list` and `pta_list` items with its signed list document (the school still chooses what to publish; adults' names on the public page are the school's decision, PRV-037). The inspection packs' committees item is `ready` when every kind that applies to the school has an active committee with no composition gap and a term that has not ended.
9. **Audit.** Every write in the same transaction (`compliance.committee.*`, `compliance.committee_member.*`, `compliance.committee_meeting.*`) with ids, kind, dates, counts and codes; never names, phones, minutes or action point text.

## Consequences

- Inspectors' most common question ("show me your committees and their last meeting") is answered from one screen, with A4 prints of the composition and of each meeting's minutes.
- New personal data: names and roles of parents and external members, optional phones, and minutes typed by staff. Two record classes (`committees`, `committee_members`, C2 with C3 columns), in the full export (phones and minutes masked unless restricted values are included), the DEK rotation, the offboarding purge and the staff member's own access report.
- The catalogue will be wrong in places. Every kind and the screen say "unverified", and the school decides who sits on its committees.

## Privacy review (release gate)

Questions for the privacy reviewer before schools are told about the register:

1. Is the notice to staff and to parents who sit on committees enough (the school's own notice; SchoolOS is the processor)?
2. Should a student representative be allowed (name only, or role only)? Not built.
3. Retention: names kept for the life of the school as the record of how a committee was constituted; phones erased when the member leaves. Is that right for parents?
4. Is keeping POSH, child-protection, anti-bullying and grievance minutes only as documents (their own access lists) the right line, or should those kinds not hold minutes at all?

## Owner questions

1. Which committees for the first release (suggested: safety, child protection, POSH IC, SMC, PTA)?
2. The menstrual hygiene circular (CBSE Acad-12/2026) and the wellbeing guidelines name duties, not a committee as far as we read them; add a committee kind if a school asks.
3. The POSH annual report date and the RTE SMC rules for Andhra Pradesh (term, meetings).
