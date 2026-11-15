# ADR-0071: CBSE Classes XI and XII: school streams, ordered subject choices as board candidate values, and the XI/XII pre-checks

| Field | Value |
|---|---|
| Status | Accepted (lead, 2026-11-16; wave F9, PO to confirm). The CBSE list is `verified: false` until a pilot school confirms it against its Pariksha Sangam screen |
| Date | 2026-11-16 |
| Deciders | Lead engineer |
| Amends / supersedes | Extends FO-10 (board candidate choices, `0104_board_candidate`) from Classes IX-X to XI-XII and FT-10 (board marks pre-check, `0118_board_marks`) for Class XII. No new data class (the subject choice is the FO-10 C2 attribute values), no new permission, no change to [ADR-0013](ADR-0013-cross-tenant-access-and-platform-privilege-separation.md) (no definer function or policy) or [ADR-0041](ADR-0041-boards-import-presets-and-alongside-mode.md) (the CBSE registration and LOC profiles stay the pre-check profiles) |

## Context

CBSE schools register Class XI students on Pariksha Sangam and send the Class XII list of candidates (LOC) with each student's subjects as CBSE codes, in the order the form takes them. Before this wave SchoolOS held board choices only for Classes IX and X (FO-10): the registration profile's subject column said "SchoolOS does not hold subject choices yet", and the Class XII practical and internal marks pre-check (FT-10) had to guess each student's electives from the class catalogue.

The CBSE curriculum 2026-27, Secondary Curriculum Part 2 (XI-XII), section 3 "Scheme of studies" and its list of subjects (read on 2026-11-16 from cbseacademic.nic.in) give:

- XI and XII are one composite course: the same subjects in both years; a minimum of five subjects;
- subject 1 is Hindi Elective (002), Hindi Core (302), English Elective (001) or English Core (301); an additional (sixth) elective may be offered; the first five subjects in the order of filling are the main subjects;
- combinations that cannot be taken together: the same language at core and elective level; Business Studies (054) with Business Administration (833); more than one of Informatics Practices (065), Computer Science (083), Information Technology (802); Mathematics (041) with Applied Mathematics (241); and the "Any One" rows of the list (music, fine arts, dance);
- per subject the theory, practical and internal assessment marks (for example Physics 70/30/-, History 80/-/20, skill electives 60/40 or 50/50).

CBSE has no "streams". Schools do: Science, Commerce, Humanities as the school defines them, each offering some subjects and requiring others.

## Decision

1. **The CBSE list is versioned configuration**, `app/students/senior_secondary.yaml` (`verified: false`, `source`, `read_on`): Group L, A and S subjects with their codes and mark split as printed, the exclusive sets with the sentence each comes from (one, Telugu 107 with Telugu Telangana 189, marked `to_confirm`), the rules (minimum 5, maximum 6 with `max_subjects_to_confirm`, subject 1 options, five main subjects), the two internal-assessment areas without codes, the pre-check profile per class, and four starter streams marked as a lead default (not CBSE's). Nothing in it was invented; a value we could not read clearly is marked "to confirm".
2. **The subject choice is the FO-10 board candidate values**, not a new table: subject 1 is `first_language`, subjects 2 onwards are `board_subjects` in order (C2, not identity fields, per source, no change request). The scheme `cbse-senior-secondary` (classes XI, XII, `entry: ordered`) is built from the YAML into the board candidate catalogue, so **one** function, `candidate_issues`, checks both IX-X and XI-XII. Two new issue reasons: `too_few` (fewer than five) and `exclusive` (a disallowed combination); DQ-032 raises them as `DQ-032-FEW` and `DQ-032-EXCLUSIVE`. Because the values are the same, the CBSE registration export (layout 3) and the LOC export carry the XI/XII subjects, and the FT-10 Class XII marks pre-check reads the student's own subjects (`subjects_from: candidate_or_catalogue`, profile version 2; the catalogue is still used for a student with none recorded).
3. **Streams are the school's own** (migration `0128_senior_secondary`, schema `sis`): `sis.senior_streams` (name, optional template key, order, retired), `sis.senior_stream_subjects` (code, `required`), `sis.senior_student_streams` (one row per student: the course is composite, so the stream carries into XII). RLS ENABLE + FORCE, composite FKs, column grants, purged with the students module, in the full export, record classes `senior_streams` (C1, no personal data) and `student_identity` (the student's stream). Stream rules (a subject the stream does not offer, a subject every student of the stream takes, no stream chosen) are **school rules**: shown on the grid and the pre-check sheet, never DQ findings, never refused.
4. **Permissions: none new.** Stream setup uses `tenant.structure.manage` with a school-wide grant (streams are academic structure); reading uses `student.read_basic`; recording a student's stream and subjects uses `student.update_nonidentity` with its scope on each student (like FO-10). No role changes, so the role fingerprint is unchanged.
5. **Behind the board configuration.** Everything applies only where Class XI or XII follows CBSE (the class to board map, else the declared boards, FR-TEN-020/021). Elsewhere the catalogue and streams answer `applies: false`, stream writes are `409 not_cbse_senior`, the grid has no rows and the three menu items are hidden (`features.senior`). The FO-10 grid keeps Classes IX-X only (it lists `entry: groups` schemes).
6. **Pre-check sheets on screen**: `GET /senior-secondary/precheck?class_code=XI|XII` lists the caller's students of the class with stream, ordered subjects (main or additional; the mark split), board issues and stream issues; the browser prints it (no server HTML print route, so no CSP change). The DQ run for `cbse-registration-2027` (XI) or `cbse-loc-2027` (XII) raises the board issues as findings.
7. **Nothing is corrected** (invariant 6): a code outside the CBSE list is refused (`422 not_in_scheme`); an incomplete or disallowed combination is recorded as typed and listed.

## Consequences

- The office types the order once; the registration export, the LOC export, DQ-032 and the marks pre-check agree because they read the same values.
- "The same subjects in XII" is true by construction (the values belong to the student, not the year); a change is a new value with history (FR-STU-003). SchoolOS does not compare XI and XII snapshots.
- The CBSE list must be re-read each session (`version` bump; DQ-032 stores the scheme version). The Class XII marks profile names History and Political Science "project" where the CBSE list prints "IA": the totals agree (a test checks every listed subject against the YAML); the component names are an owner question.
- A school that starts XI/XII on CBSE later only needs its board settings; nothing to migrate.

## Owner questions

1. Is a seventh elective accepted (the scheme's table shows one additional subject; explanation iv mentions 6/7 subjects)? Lead default: six.
2. Are Telugu (107) and Telugu Telangana (189) alternatives? Lead default: yes (one serial number in the list).
3. Do the starter streams fit the pilot schools?
4. Should the photograph tick be required for the Class XI registration? Lead default: yes, as for the LOC.
