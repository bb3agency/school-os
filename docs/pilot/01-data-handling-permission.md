# Data-handling permission for imports and register photos (pilot cover sheet)

> **DRAFT for the owner and legal review; not legal advice.** Written by SchoolOS engineering
> (wave F16, lead decision D105). The permission letter itself already exists: it was drafted on
> 2026-11-08 (lead decision D81) as [docs/legal/data-handling-permission.md](../legal/data-handling-permission.md)
> v0.1, to be signed as Annex E of the [DPA](../legal/dpa-template.md). docs/14 §3 still says
> "not drafted yet"; that wording is out of date (the lead owns docs/14). This sheet does not
> repeat the letter. It (1) re-checks every as-built statement in the letter against the code on
> `main` 96cbe101 (2026-11-23), (2) lists the values to fill in for the pilot school and (3)
> lists what the owner or a lawyer must decide before signing.

| Field | Value |
|---|---|
| Version | 0.1 (2026-11-23) |
| Covers | docs/14 §3 gate row "Data-handling permission for imports/photos documented" (tracker row 9a: [06-pilot-gate-tracker.md](06-pilot-gate-tracker.md)) |
| Letter | [docs/legal/data-handling-permission.md](../legal/data-handling-permission.md) v0.1 (BRD assumption A1, docs/08 §1, §5, §7) |
| Signed with | The DPA ([dpa-template.md](../legal/dpa-template.md) v0.2) as its Annex E |
| Recorded in the app | Not separately; the school records the DPA date under Privacy → DPDP readiness, item `dpa_signed` |

## 1. Check of the letter against the code (96cbe101)

Every statement below was checked in the code on 2026-11-23. Result: **the letter matches the
code; no change to the letter is needed.**

| Letter § | Statement | Where it is true in the code | Result |
|---|---|---|---|
| 1.1 a | XLSX or CSV, up to 10 MB and 5,000 rows | `apps/api/app/imports/config.yaml` `limits.max_file_bytes: 10485760`, `max_rows: 5000` | matches |
| 1.2 | Upload and map with `import.run`; add, revert and confirm photographed rows with `import.commit` | `apps/api/app/authz/permissions.yaml` | matches |
| 1.3 | No import for staff lists; staff are invited one by one | No staff import route in `apps/api/app/staff/api.py` or `apps/api/app/imports/` (the staff register added in wave F8 is typed in, ADR-0067) | matches |
| 3 | From a photograph only the `fields` of `apps/api/app/extraction/config.yaml` are kept | `fields`: admission_no, admission_date, full_name, gender, dob, father_name, mother_name, mother_tongue, nationality | matches |
| 3 | A cell of a sheet with a full Aadhaar number is skipped, with a warning on the row, and not saved in any record | `apps/api/app/imports/validation.py`; test `tests/imports/test_validation.py::test_SEC_013_FR_DDA_562_a_cell_with_a_full_aadhaar_is_skipped_and_never_kept` | matches |
| 3 | 12-digit numbers passing the Aadhaar check are masked in what was read from a photograph | `apps/api/app/core/redaction.py` (Verhoeff); `apps/api/app/extraction/sanitize.py`; test `tests/extraction/test_api.py::test_SEC_013_confirm_refuses_a_full_aadhaar_roll_number` | matches |
| 5.1 | Files stored in a private, encrypted S3 bucket in ap-south-1, backups in ap-south-2 | `infra/terraform/modules/s3/main.tf` (files bucket with the data KMS key) | matches |
| 5.2 | Files are virus-checked before they are read | `SOS_AV_SCANNER=clamav` in staging and prod (`dev-noop` is refused there); test `tests/documents/test_scanning.py::test_SEC_016_dev_noop_scanner_is_refused_in_production_like_envs` | matches |
| 6.1 | Register-photo provider not chosen; only `fake` (refused in staging and prod) and `not-configured` exist | `ExtractionProviderKind` in `apps/api/app/core/config.py`; `apps/api/app/extraction/providers.py` | matches |
| 7 | Revert window 24 hours, refused with `import_has_dependents` when other records depend on the import | `revert_window_hours: 24` in `apps/api/app/imports/config.yaml`; `apps/api/app/imports/service.py` | matches |
| 7 | Raw file kept 90 days; the school may set 7-90; daily job `imports.purge_raw_files` | `raw_file_retention_days: 90`; `apps/api/app/admin/retention.yaml` `import_raw_files` (min 7, max 90); S3 rule `import-raw-90d` as a backstop | matches |
| 7 | Copies of automatically deleted files expire within 1 day | S3 rule `discarded-1d` in `infra/terraform/modules/s3/main.tf` | matches |
| 7 | A photograph still used as evidence cannot be deleted (`document_in_use`); others can be deleted by `document.manage_acl`, with a 90-day recovery window | `apps/api/app/documents/service.py`; `apps/api/app/authz/permissions.yaml` | matches |
| 7 | Offboarding: data deleted within 30 days, keys destroyed, certificate issued | `offboarding.deletion_deadline_days: 30` in `apps/api/app/platform/billing.yaml`; ADR-0029 | matches |

## 2. Values to fill in for the pilot school

| Placeholder | Pilot value | Who supplies it |
|---|---|---|
| `{{school_legal_name}}`, `{{school_address}}` | The trust or society that runs the school, as in its recognition order | School |
| `{{schoolos_legal_name}}`, `{{schoolos_address}}` | SchoolOS's legal entity | Owner (**DECIDE**: the entity that signs; the same as on the invoices, tracker row 8) |
| `{{tier}}` | `shared` for the pilot unless the school buys a dedicated host | Owner |
| `{{registers_list}}` | For example "the admission register (all years on roll)" | School |
| `{{onboarding_people}}` | Names or roles of SchoolOS people who sit with the office on import days | Owner |
| `{{raw_file_retention_days}}` | The school's setting on the Data retention screen; suggest **7** for the pilot (the shortest allowed) | School |
| `{{privacy_contact_name}}`, `{{privacy_contact_email}}` | The school's privacy contact (the same as in Settings → Privacy) | School |
| `{{schoolos_contact_email}}` | The support or privacy mailbox (see [05-support-and-escalation.md](05-support-and-escalation.md)) | Owner |
| `{{dpa_date}}`, `{{effective_date}}`, signatories | On signing | Both |

## 3. Points to decide before signing

The letter marks these **(to confirm)**; none of them is settled by the code.

1. **DECIDE (owner):** the register-photo provider. Recommendation for the pilot: photo reading
   stays off (`not-configured`); the school's staff type rows in and the photographs are stored
   only as evidence. Then letter §6.1 can say so plainly, and no provider has to be added to the
   sub-processor list ([03-sub-processors.md](03-sub-processors.md) §2) before the pilot.
2. **DECIDE (owner):** whether SchoolOS onboarding staff ever receive the school's files by
   e-mail or messaging (letter §4.2). Recommendation: never; the school's staff upload under
   their own accounts.
3. **DECIDE (owner):** whether SchoolOS supplies a device or app for photographing (letter §4.3).
4. **DECIDE (owner):** whether a staff-list import is needed for the pilot (letter §1.3). There
   is none in the product.
5. **DECIDE (owner, engineering):** whether parsed import rows should be deleted with the raw
   file, and whether rejected or never-confirmed photographs should get a deletion period (letter
   §7). Today both stay until offboarding. A change is product work with a new FR id.
6. **DECIDE (owner, engineering):** whether a withdrawal of the permission should switch off the
   import and photo screens for the school, and allow deleting a spreadsheet sooner than 7 days
   (letter §8.2-§8.3). There is no such switch today.
7. **DECIDE (lawyer):** the letter as a whole; one professional review before the first paid
   school (D30).
