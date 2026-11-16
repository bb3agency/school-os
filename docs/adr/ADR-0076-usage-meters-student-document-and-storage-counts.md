# ADR-0076: Usage meters: student, document and storage counts

| Field | Value |
|---|---|
| Status | **Accepted (lead, 2026-11-16; wave F11, lead decision D94, PO to confirm)** |
| Date | 2026-11-16 |
| Deciders | Lead engineer (wave F11, agent C) |
| Amends / supersedes | Amends [ADR-0020](ADR-0020-control-plane-boundaries-and-guaranteed-audit-copies.md) §2 (what the control plane may read on the tenant side; amendment B9) and settles the open note in [ADR-0013](ADR-0013-cross-tenant-access-and-platform-privilege-separation.md) A4 ("tables that `core.tenant_usage_summary` will count in later milestones"). Related: [ADR-0038](ADR-0038-commercial-catalogue-one-time-fee-and-ai-answer-bundles.md) (per-student plans and bundles), [ADR-0058](ADR-0058-signed-heartbeat-answer.md) (the signed heartbeat answer) |

## Context

Plans can be priced per student (`pricing_model: per_student`, `included_students`,
`per_student_price_inr`) and carry `students`, `documents` and `storage_gb` limits whose 80 % and
100 % crossings are recorded and told to the school (FR-PLT-021, D57). Both need real numbers.

The roadmap still read "students, storage and documents are still 0 (`core.tenant_usage_summary()`
counts memberships, sections and years only); counting `sis`/`kb` rows means `definer_access` on
those tables". In fact the audit fix of 2026-10-17 (L-09, commit `a8f798eb`) already counts them
in `platform/usage.py` through the school's own `tenant_session`, the path ADR-0020 amendment B2
opened for the AI answer count. That fix widened the pinned SQL relations in
`apps/api/tests/platform/test_boundaries.py` but no ADR recorded it, and a dedicated school's own
Plan and billing page still showed no usage at all.

Two ways to count across schools exist:

1. grow the definer `core.tenant_usage_summary()` (ADR-0013): needs a `definer_access` policy on
   `sis.students`, `kb.documents` and `kb.document_versions` and new `sos_definer` grants, so a
   function running for the control plane could read the student and document tables of every
   school;
2. count inside each school's own RLS context (`tenant_session`, role `sos_app`, ADR-0020 B2):
   the query sees only that school's rows, and only the numbers come back.

## Decision

1. **Path.** The usage meters use option 2 only. No `SECURITY DEFINER` function, no
   `definer_access` policy, no grant and no migration is added. `core.tenant_usage_summary()`
   keeps counting memberships, users, sections and academic years and will not grow; the
   ADR-0013 A4 note about tables it "will count" is closed by this ADR.
2. **Relations.** Raw SQL in `app/platform/usage.py` (the only platform file besides
   `tenant_audit.py` that may open `tenant_session()`) may name exactly these tenant-side
   relations, and no other platform file may name a `sis.*` or `kb.*` relation:

   | Relation | What is counted | Columns read |
   |---|---|---|
   | `audit.events` | distinct users with an audited action that IST day (ADR-0020) | `tenant_id`, `actor_type`, `actor_id`, `occurred_at` |
   | `kb.queries` | questions and billable AI answers that IST day (ADR-0020 B2) | `tenant_id`, `status`, `route`, `created_at` |
   | `sis.students` | active students | `tenant_id`, `status` |
   | `kb.documents` | active documents | `tenant_id`, `status` |
   | `kb.document_versions` | stored bytes | `tenant_id`, `status`, `size_bytes` |

   `apps/api/tests/platform/test_boundaries.py` (`SQL_ALLOWED`) pins this list; the
   `tests/platform/test_usage_meters.py` checks pin it as an exact set, the columns of the
   holdings query and its aggregates (two `count`, one `sum`).
3. **What each count means.** Counted once a day by the collector (01:30 IST) and on every
   dedicated heartbeat:
   - **Active students** (`students_active`): students whose record status is `active`.
     Provisional (enquiry or not yet admitted), left and graduated students do not count. The
     record status is the school's current roll: a student who leaves or finishes becomes `left`
     or `graduated`, and promotion moves the active enrolment to the new year. *(Lead decision D94,
     PO to confirm: the brief's "active students in the current academic year" is read as this
     status; a join to `sis.enrollments` and the current `core.academic_years` row was rejected
     because it undercounts students imported without a section and every student between
     marking the new year current and promotion, which would bill a per-student school too
     little, and it would widen the pinned relations by two.)*
   - **Documents** (`documents`): documents with status `active` (archived ones do not count).
   - **Stored bytes** (`storage_bytes`): the recorded `size_bytes` of every document version that
     is not `quarantined` (quarantined uploads are discarded, not kept; archived documents'
     versions are still stored, so they count). Certificate PDFs, exports and print jobs are
     not counted in M0 (follow-up). *(Superseded by the amendment of 2026-11-16 below: they
     are counted.)*
   Never a name, ID, admission number, title or file key of a student or document leaves the
   school's session.
4. **Dedicated tier.** The host runs the same `usage.snapshot` locally (its own
   `tenant_session`) and sends the counts in its signed heartbeat (`usage`), which the control
   plane stores in `platform.usage_daily` (`source = 'heartbeat'`). The signed heartbeat answer's
   billing summary (`HbBillingSummary`, ADR-0058) now also carries `usage_date` and `usage`: the
   latest counts the control plane holds for that school measured against the plan's limits
   (`app/platform/meters.py`, shared with the shared tier's page). Older hosts ignore the two
   fields. The school's Plan and billing page on a dedicated host shows them like the shared
   tier does.
5. **Billing.** Per-student invoice lines keep using `students_active` of the last day collected
   before the period starts (`billing._default_lines`); the plan-limit crossings keep using the latest
   row. No price, plan or `billing.yaml` value changes.

## Consequences

- Good: per-student plans bill real numbers and the students, documents and storage limits alert,
  on both tiers, with no new cross-tenant read path: each count runs under RLS in the school's own
  context, and only numbers reach `platform.usage_daily`.
- Good: the reach of the control plane into tenant tables is written down, pinned as an exact set
  and cannot grow without a test failing.
- Bad / costs: one aggregate query per school per day on the shared tier (indexed on
  `tenant_id`; counts over one school's rows). Students who are `active` but no longer attend
  (the school has not marked them left) are counted until the school updates the record; the
  readiness and data-quality checks already prompt for that.
- Follow-up: count other stored files (certificate PDFs, export files) towards `storage_bytes`
  when the `storage_gb` limit is first enforced commercially. *(Done by the amendment of
  2026-11-16 below.)*

## Amendment 2026-11-16 (wave F12): generated files in stored bytes

*(Lead decision D95, PO to confirm; FR-PLT-074..079.)*

1. **What is counted.** `storage_bytes` is the sum of sizes recorded when each file was
   written; S3 is never read (no list, head or inventory call from the meter):

   | Kind | Where the size is recorded | Counted while |
   |---|---|---|
   | Documents the school uploaded | `kb.document_versions.size_bytes` | the version is not `quarantined` |
   | Generated documents: certificate, fee receipt and report card PDFs (also tax certificates and holistic progress cards, stored under those purposes) | `kb.document_versions.size_bytes`, purpose from `kb.documents.purpose` | the version is not `quarantined` (archived or cancelled certificates' PDFs are still stored, so they count) |
   | Export, board/portal pre-check and print-job files (hall tickets, consent forms, packs, ...) | `ops.export_files.size_bytes` | their export's `files_deleted_at` is null |
   | The school's full data export archive | `ops.tenant_exports.size_bytes` | its `files_deleted_at` is null |

   Generated documents were already inside `storage_bytes` (they are document versions); export
   files and data exports are new. Expired or purged exports (`files_deleted_at` set) are not
   stored and are not counted. The parent notice renders (`ops.parent_notices.pdf_key`,
   `png_key`) and CBSE disclosure renders (`ops.disclosure_snapshots.pdf_key`, `html_key`) are
   **not** counted: they are cached copies under the 7-day `export-7d` bucket rule, remade on
   demand, and their rows cannot show whether the object still exists; recording a size for
   them would count files the bucket already deleted. Derived page images and upload staging
   objects are not counted either (no row records them; staging objects live at most an hour).
2. **Relations.** The pinned list of §2 grows by three, still read only inside the school's own
   `tenant_session` by `app/platform/usage.py` (no definer function, policy or grant):

   | Relation | What is counted | Columns read |
   |---|---|---|
   | `kb.documents` | (also) which versions are generated documents | `tenant_id`, `id`, `purpose` |
   | `kb.document_versions` | stored bytes | `tenant_id`, `document_id`, `status`, `size_bytes` |
   | `ops.export_files` | export, pre-check and print-job bytes | `tenant_id`, `export_id`, `size_bytes` |
   | `ops.exports` | whether the export's files are purged | `tenant_id`, `id`, `files_deleted_at` |
   | `ops.tenant_exports` | full data export bytes | `tenant_id`, `size_bytes`, `files_deleted_at` |

   `test_boundaries.py` (`SQL_ALLOWED`) and `test_usage_meters.py` pin the relations and the
   columns per alias; the generated purposes copied into `usage.py` are pinned equal to
   `documents.service.GENERATED_PURPOSES` by `test_usage_stored_files.py`.
3. **Breakdown.** `platform.usage_daily.generated_file_bytes` (migration `0141_file_sizes`,
   nullable, `<= storage_bytes`) keeps the generated part; the heartbeat's `usage` carries it as
   an optional field (older hosts omit it: unknown). The school's Plan and billing page
   (`stored_files`: `documents_bytes`, `generated_bytes`) and the operator usage view show the
   split. Byte counts only: no file name, key, title or student.
4. **Billing.** The `storage_gb` limit and its 80 % / 100 % crossings use the larger total. No
   price, plan or `billing.yaml` value changes.

## Alternatives considered

| Option | Why not chosen |
|---|---|
| Grow `core.tenant_usage_summary()` with `definer_access` on `sis.students`, `kb.documents`, `kb.document_versions` | Gives a definer function running for the control plane a read path into every school's student and document tables (ADR-0013); the per-school count needs none of it |
| Count only students with an active enrolment in the current academic year | Undercounts imported students without a section and the gap between the new year and promotion, so per-student billing would drop; needs two more pinned relations (D94) |
| Live counts on the dedicated host's billing page (query the host's DB on each request) | A second counting path in `tenant_api.py` and another pinned file; the heartbeat answer already carries the same numbers at most a day old, like the shared tier |

## Related requirements

FR-PLT-020, FR-PLT-021, FR-PLT-030, FR-PLT-070..073; ADR-0013, ADR-0020 (amendment B9),
ADR-0038, ADR-0058; docs/16 §5.10, §5.18, §11; docs/05 §usage.
