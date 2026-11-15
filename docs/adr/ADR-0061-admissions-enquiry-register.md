# ADR-0061: Admissions desk: a staff-entered enquiry register for prospective families

| Field | Value |
|---|---|
| Status | Accepted (lead, 2026-11-15; docs/14 D89, PO to confirm). **Release gate:** the privacy review of the new data class (docs/08 §17) signs off before any school switches the desk on in production |
| Date | 2026-11-15 |
| Deciders | Lead engineer |
| Amends / supersedes | Adds a data class to docs/05 §2 and §13 and a record class to the DPDP pack ([ADR-0048](ADR-0048-dpdp-processor-pack-and-data-principal-requests.md)); adds one utility template to the WhatsApp catalogue ([ADR-0043](ADR-0043-whatsapp-parent-messages-via-meta-cloud-api.md)); no change to [ADR-0046](ADR-0046-parent-link-pages-and-tokens.md) (no parent write) or [ADR-0013](ADR-0013-cross-tenant-access-and-platform-privilege-separation.md) (no definer function or policy) |

## Context

Private schools in Andhra Pradesh fill seats from walk-ins, phone calls, WhatsApp messages,
referrals by current parents and staff, signboards, pamphlets and social media. The office keeps
these enquiries in a notebook or a spreadsheet; follow-ups are missed, nobody knows which source
brings admissions, and on admission day the clerk types the family's details again
(docs/research/2026-11-selling: "SchoolOS selling point features" rank 5, `admissions_parents_payments.md`,
`buyer_pains.md`). Every competing ERP has an "enquiry" or "CRM" module; most of them also send
promotional bulk messages and push the data into marketing dashboards.

SchoolOS so far held data only about enrolled students, their guardians and staff. An enquiry is
about a child who is **not** a student and may never be one: a new data class.

## Decision

1. **New data class "prospective families"** (`sis.admission_enquiries`, `sis.admission_enquiry_events`):
   the child's **first name only**, the class and academic year sought, the guardian's name and
   phone, the source tag, the stage, the assignee and follow-up date, the current appointment,
   short notes (at most 500 characters; any 12-digit Aadhaar-like number is refused), whether the
   family agreed to a WhatsApp confirmation on this number (who recorded it and when), a confirmed
   sibling link, a duplicate link, and after admission the student and the fee receipt.
   Classification C2; the guardian's name and phone are **C3 at rest**: encrypted with the
   school's data key (associated data `tenant_id|sis.admission_enquiries|<column>|<id>`), the phone
   also as a blind index computed exactly like guardians' phones (purpose `guardian_phone`) so the
   sibling suggestion and the access report of a guardian can match it, plus its last four digits.
   Key rotation re-encrypts both (`register_reencryptor("admissions")`). The full name, date of
   birth and other identity fields are typed only at admission, from the admission register.
2. **Purpose: admission follow-up only.** The register serves the office calling back, showing
   the school, admitting the child and the owner seeing how admissions go. Invariant 14 applies in
   full: no marketing analytics on identifiable data, no lookalike lists, no sharing with anyone
   outside the school, no export of identifiable enquiry data except the school's own full data
   export (`tenant.export_all`; phone numbers masked unless the export includes sensitive data).
   Reports are counts (by source, stage, class, week, conversion per source, overdue follow-ups);
   the names of overdue enquiries are shown only to holders of `admissions.read`. Counts under 5
   are **not** suppressed: it is the school's own pipeline, shown to its own management.
3. **Staff entry only.** There is no public enquiry form in this wave: a form a parent fills in on
   the web would be a parent write, which ADR-0046 does not allow. The office records what the
   family said in person, on the phone or in a message. A parent web form needs its own ADR
   (CAPTCHA-free abuse limits, consent text, a public handle kind).
4. **Retention (lead default).** An enquiry that did not lead to an admission is deleted
   **12 months after its admission season closes**; the season of an academic year closes 90 days
   after the year starts (`app/admissions/config.yaml`). An admitted enquiry keeps its link to the
   student (for conversion counts) but loses the guardian's name, phone, notes and call notes at
   the same time: the student's record holds them now. The daily job
   `admissions.purge_closed` asks the legal hold check first (ADR-0059; record class
   `admission_enquiries`, scope class; an admitted enquiry of a held student is kept).
5. **Lawful basis and notice.** The family gives its details to ask for a seat (DPDP Act s.7(a),
   a voluntary provision for a specified purpose); the office tells them, in the words of the
   office guide (`docs/guides/admissions-desk.md`), that the school keeps them to follow the
   enquiry up and deletes them if the child does not join. Erasure on request is allowed (it is
   not an official record): `admissions.service.erase_for_subject` deletes the enquiries of a
   guardian (by phone or confirmed sibling link) or of an admitted student; the access report shows
   them (`app/privacy/subjects.yaml`).
6. **Messages: one utility template.** The only WhatsApp message is `admission_appointment`, the
   confirmation of a visit or interaction the family booked (school, "school visit" or "admission
   interaction", the child's first name, date and time). It is sent only to the enquiry's number,
   only when the family agreed to it for that number (recorded on the enquiry, reset when the
   number changes), only for an appointment ahead and once per appointment time. No promotional
   or "admissions open" messages, ever: Meta bills marketing templates at a higher rate, needs a
   marketing opt-in, and its policy limits them; the catalogue refuses any non-utility category.
   Otherwise the office calls and logs the call outcome.
7. **Admission keeps the register as the legal anchor (BR-01).** "Admit" creates the student
   through `students.service.create_student` with the values the office wrote in the admission
   register (source `admission_register`, recorded **unverified** like every new value), the
   guardian from the enquiry (or links the confirmed sibling's existing guardian), and with fees on
   the admission fee receipt through `fees.service.collect_admission_fee`. The admission number is
   a **proposal** (the next number of the register's latest series), which the office checks
   against the physical register. Nothing existing is changed or merged; duplicate enquiries are
   shown and may be closed as duplicates, never merged silently.
8. **Switch and permissions.** The school setting `admissions_enabled` (default **off**, audited
   with its value) shows the module; off, every route answers 404 `module_hidden` and the jobs skip
   the school. Seats per class are the school setting `admission_seats` (class code -> seats).
   Permissions (lead defaults): `admissions.read` and `admissions.manage` for the principal, office
   admin and office staff; `admissions.admit` for the principal and office admin (also needs
   `student.create`, and `fee.collect` to take the fee); `admissions.reports` (counts) for the
   owner and principal. Release step: `python -m app.identity.sync_system_roles --apply`.

## Consequences

- Good: the office stops losing enquiries, follow-ups are reminded (in-app, counts only), the
  admission is typed once, the owner sees which source brings children, and the module shows how
  SchoolOS treats children's data differently from marketing-led ERPs.
- Good: the sibling suggestion links a new child to the existing guardian record instead of
  creating a second copy of the same parent.
- Cost: a new data class with its own retention job, access report section, erasure, export and
  purge registration; one more template for each school's WABA.
- Risk: offices may type full names or other details into the notes; the field is short,
  Aadhaar-checked and covered by retention and erasure, and the guide says what not to write.
- Risk: a school may want promotional broadcasts to past enquiries. That is refused by design
  (decision 6); a future change needs a new ADR and a marketing opt-in model.

## Open questions (PO to confirm)

- Retention period and the 90-day season close (D89 defaults).
- Whether `admissions.read` should also go to the owner (today counts only).
- A public enquiry form (needs a new ADR, decision 3).
