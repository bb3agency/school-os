# ADR-0066: Holistic progress cards for Classes I-VIII (staff-keyed self, peer and parent sections; versioned PARAKH-shaped format files; per-school switch off by default)

| Field | Value |
|---|---|
| Status | Accepted (lead, 2026-11-15; docs/14 D90, PO to confirm). **Release gate: the privacy review below.** Built behind a per-school switch that is off by default; no school turns it on until the privacy review accepts this ADR and a person has checked the format files against the official PARAKH cards |
| Date | 2026-11-15 |
| Deciders | Lead engineer |
| Amends / supersedes | Adds a new data class (CLAUDE.md §2 "new data class": a child's self-assessment, peers' assessment of a child, and the parent's feedback). No change to the authorization model, [ADR-0013](ADR-0013-cross-tenant-access-and-platform-privilege-separation.md) (no definer function or policy), [ADR-0046](ADR-0046-parent-link-pages-and-tokens.md) (no parent page) or [ADR-0048](ADR-0048-dpdp-processor-pack-and-data-principal-requests.md) (one more contributor) |

## Context

NEP 2020 asks for a "holistic, 360-degree, multidimensional" progress card. NCERT's PARAKH has published Holistic Progress Card (HPC) formats for the foundational (Classes I-II, after the Balvatika years), preparatory (III-V) and middle (VI-VIII) stages. Each card has, per term:

- a part about the child ("all about me": likes, interests, family, aspirations), filled in by the child or with the teacher's help;
- the teacher's assessment per curricular domain or subject, against competencies, on a descriptor scale (not marks);
- the child's **self-assessment** and a **peer assessment** (classmates' view), usually as tick boxes or smileys on short statements;
- the parent's feedback (how the child is at home, the parent's view of the child's progress);
- attendance and an overall teacher's note.

Competitors (Class ON, Studybase, Careerbook) market PARAKH HPC modules. No AP order or CBSE circular making the HPC mandatory for private schools was found (docs/research/2026-11-selling, rank 10). It is a "be NEP-ready" feature that follows marks-based report cards (FT-04, D89) as a template family.

Two things make it more than another report-card format:

1. **Self, peer and parent sections are a new data class.** They are a child's view of themselves, other children's view of a child and a parent's view of their child at home. None of them is a school record in the way marks are, and peer assessments are written *by* children *about* another child.
2. **The official formats are PDFs with artwork and long texts**, revised by NCERT from time to time. SchoolOS must not copy the artwork or long text, and must not claim a format is "the PARAKH card" until a person has checked it.

## Decision

1. **A separate module, `app.hpc`, owns the cards.** Tables (migration `0121_hpc_cards`): `sis.hpc_class_formats` (the format a class follows in a year), `sis.hpc_entries` (one value per student, term, part, domain and item), `sis.hpc_batches` and `sis.hpc_cards` (frozen cards per section and term). It reads the roster, the academic structure, the letterhead and attendance only through other modules' `service.py` (students, tenancy, academics `attendance_summary`), and prints through the same pipeline as report cards: `app.core.pdf` on the Chromium workers (queue `pdf`), the outbox, and `documents.store_generated_document` (purpose `report_card`, so the existing role ACL, virus scan and download path apply).
2. **Versioned format files, `verified: false`.** One YAML file per stage and version in `app/hpc/formats/` (`parakh-foundational.v1.yaml`, `parakh-preparatory.v1.yaml`, `parakh-middle.v1.yaml`), validated at load like the disclosure formats (ADR-0051): stable keys, terms, descriptor scales, and parts (`teacher`, `self`, `peer`, `parent`, `about_me`), each with domains and items. Items are a descriptor level on the part's scale or a short text with a maximum length. The files hold **structure and short labels only** (no artwork, no copied paragraphs); the scale names (e.g. Beginner, Progressing, Proficient, Advanced) are **our reading** of the PARAKH cards. Every file carries its `sources` and `verified: false`; the setup screen and every printed card say "format not yet checked against the official PARAKH card" until a person sets `verified: true` in a new file version. A batch keeps the format key and version it was generated with; a new version never changes a frozen card.
3. **Staff key everything in from paper.** There is **no student login, no parent login and no parent web form**. The child fills in the self and peer sheets on paper in class, the parent fills in the feedback sheet at home or at the PTM, and a member with `hpc.record` keys the result into the entry grid. SchoolOS never records **which** classmate gave a peer assessment: the teacher keys in the class's consolidated view of each child. Free texts are short (at most the item's `max_length`, never more than 300 characters), refused when they hold a full Aadhaar number, and never derived from flags, behaviour notes or wellbeing referrals.
4. **Purpose limit (invariant 14).** HPC data is used only to print the child's progress card for the school and the family. It never feeds insights, early-warning flags, the weekly brief, Ask, analytics, rankings or exports other than the school's full export. Import-linter forbids `app.insights`, `app.brief` and `app.knowledge` from importing `app.hpc`; the card has **no rank** and no comparison with other children.
5. **Permissions (lead default, PO to confirm).** `hpc.read` (principal, exam coordinator school-wide; class teacher scoped to their sections), `hpc.record` (class teacher scoped; principal and exam coordinator school-wide, so the principal still holds every grant of a class teacher and can appoint one), `hpc.setup` (principal, exam coordinator: the format per class), `hpc.generate` (principal, exam coordinator), `hpc.approve` (principal). A section, batch or card outside the caller's reach is 404. Approval works like report cards: generation freezes every card, the principal approves, then one PDF per card is queued; entries are frozen while the term's batch is approved.
6. **Per-school switch `hpc_enabled`, off by default** (tenant settings, `tenant.settings.manage`, audited with its value). While it is off every HPC route answers 404 `module_hidden` and the menu hides the cards. Turning it off keeps the recorded entries and cards.
7. **Record classes.** `hpc_formats` (the class formats; no personal data) and `hpc_records` (entries, batches, cards; **C2**, retention "life of the school" like report cards, erasure `refused_official_record` for the approved cards). The access report lists a student's entries and cards (the levels and texts of their own card only; never another child's peer view of them is attributed to anyone). The offboarding purge, the full export and the subject-report registry cover every table.
8. **Audit.** Saving entries (`hpc.entries_saved`: counts only, never values or texts), setting a format (`hpc.format_set`), generating (`hpc.generated`), approving (`hpc.approved`), print views (`hpc.print_viewed`), downloads (`hpc.downloaded`) and stored PDFs (`hpc.pdf_stored`) are audited in the same transaction. Logs carry ids and counts only.

## Consequences

- Good: a school can show NEP-shaped cards for Classes I-VIII from its own paper process, with no new logins and no child-facing surface.
- Good: the purpose limit and the boundary are enforced by import-linter, RLS with composite FKs, the switch and tests, not by convention.
- Good: format changes by NCERT are a new file version; frozen cards keep the version they were made with.
- Cost: one more module, five permissions, two record classes, one PDF task. Release step: `python -m app.identity.sync_system_roles --apply` (new grants).
- Risk: the format files are our reading, not the official cards. Mitigated by `verified: false`, the printed notice and the owner question below.
- Risk: keying self and peer sheets is extra office work. The grid is built for fast keyboard entry (number keys for levels, arrows, autosave).

## Privacy review (release gate)

Before any school turns HPC on, the privacy review must answer:

1. Is C2 right for self and peer assessments, or should their texts be C3 (encrypted)? Today only levels and short texts are stored, no peer identity.
2. Must the school's privacy notice to parents mention self and peer assessments, and should a parent be able to ask that their child does not take part in peer assessment?
3. Is "life of the school" the right retention for the entries behind an approved card, or should the entries go once the card is approved and stored (the card keeps the content)?
4. Should the access report to a parent show the peer section of their own child's card (it is the class's view of the child, not attributed)?
5. Should HPC data ever be shown to the child (not planned)?

Before the product says "PARAKH format", a person must check each file against the official PARAKH PDF for its stage and publish a new version with `verified: true`.

## Requirements

FR-HPC-001..FR-HPC-040 (docs/03 §3.15b), US-3501..US-3505 (docs/02 C35), docs/05 §5.8, docs/08 §19 (record classes `hpc_formats`, `hpc_records`), docs/09 "Holistic progress cards".
