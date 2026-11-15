# ADR-0069: School groups: trusts and societies running several schools, with one consolidated invoice

| Field | Value |
|---|---|
| Status | Accepted (lead, 2026-11-15; wave F8; PO to confirm the discount rule and the open questions below) |
| Date | 2026-11-15 |
| Deciders | Lead engineer |
| Amends / supersedes | Extends the control-plane billing model of docs/16 §7 (a billing account no longer always belongs to one school). No change to [ADR-0013](ADR-0013-cross-tenant-access-and-platform-privilege-separation.md) (no definer function or `definer_access` policy), [ADR-0017](ADR-0017-platform-admin-panel-architecture.md) or [ADR-0020](ADR-0020-control-plane-boundaries-and-guaranteed-audit-copies.md) (no new tenant read: `tests/platform/test_boundaries.py` is unchanged). Does **not** amend [ADR-0015](ADR-0015-deployment-and-commercial-model.md): a group dedicated host is out of scope |

## Context

The target market includes small groups of 2-10 campuses run by one trust, society or company (docs/research/2026-10-market/report.md; BRD §11 names "groups" as dedicated-tier buyers). FA-09 (docs/research/2026-11-features/ai-platform.md) found that the model supports none of it: a billing account belongs to exactly one school (`0005_platform`, `billing_accounts.tenant_id UNIQUE`), so a trust gets one invoice, one one-time fee and one subscription per school, with no group price. The trust's accountant wants **one tax invoice** a month with a line per school, made out to the trust's legal name and GSTIN, and a price that rewards the second and later schools.

The control plane must stay a control plane: it never reads a school's own data (ADR-0020), it holds no student data (invariant 1, docs/16 §3), and a school's staff never see another school.

## Decision

1. **A group is a control-plane record.** `platform.school_groups` (migration `0123_school_groups`): name, legal name, kind (`trust`, `society`, `company`, `other`), optional GSTIN and PAN, operator notes, status (`active`, `archived`). `platform.school_group_members` attaches a school (a `platform.deployments` row) to at most one group (primary key `tenant_id`). Both are written only by `sos_platform` (default privileges); `sos_app`, `sos_definer` and `sos_readonly` get nothing. No RLS (the `platform` schema rule). Business contact data only, never student data.
2. **One optional billing account per group.** `platform.billing_accounts` gains `group_id` (unique); an account belongs to exactly one school or one group (`CHECK num_nonnulls(tenant_id, group_id) = 1`). Without a group account, the group's schools are invoiced one by one exactly as before.
3. **The consolidated invoice is an ordinary invoice of the group.** `platform.invoices` gains `group_id`; a group invoice has `group_id` and no `tenant_id` or `subscription_id` (`invoices_owner` CHECK). It is built from the platform's own **school drafts**: the monthly run keeps drafting per subscription (plan, per-student lines, one-time fee, AI bundle and overage; FR-PLT-015, ADR-0038), then an operator consolidates the drafts whose period starts in a month. Their lines are copied, one block per school, each line prefixed with the school's name (`invoice_lines.tenant_id`, `source_invoice_id`), the group discount (5) is added, and GST is computed on the whole invoice at the group's place of supply (CGST + SGST in the supplier's state, IGST otherwise; half-up to paise). Numbering, issue, PDF, manual payments, payment links (FA-13), void and the overdue sweep are the existing flows; payments and payment links of a group invoice carry `group_id` instead of `tenant_id`.
4. **School drafts stay drafts, marked.** A consolidated draft sets `consolidated_into_id` on each school draft it bills. The draft keeps blocking a second invoice for its period and its one-time fee and AI overage months (the existing overlap and "billed once" rules read live invoices of the subscription), it cannot be edited, issued or discarded while marked (409 `consolidated`; DB check: a marked invoice is a draft), and it is freed again when the group draft is discarded or the issued group invoice is voided. An overdue group invoice makes each billed school's subscription past due, and paying it clears them (the sweep and settle follow `consolidated_into_id`). Suspension stays manual (docs/16 §9.3).
5. **Group discount as a versioned rule.** `billing.yaml` `groups.discount` (`verified: false`, PENDING PRODUCT OWNER): a percentage off the recurring lines (`subscription`, `per_student`) of the school at position *p* on the invoice (attach order), the highest band whose `from_school` *p* reaches: lead default 5 % from the 2nd school, 10 % from the 5th. One `discount` line per (SAC, GST rate) per school, before GST. The one-time fee, AI bundle and overage are not discounted. The preview and the console say the rule is unconfirmed.
6. **Permissions.** `platform.groups.read` (owner, billing admin, viewer) and `platform.groups.manage` (ᴿ step-up; owner, billing admin) for groups, members and the group billing account; the consolidated invoice uses `platform.invoices.read` / `platform.invoices.manage`, like every invoice. roles.yaml names no two-person rule for billing actions (issuing an invoice is one operator today), so attaching, detaching and consolidating are one-operator actions (lead default, pinned by `test_FR_PLT_051_group_actions_need_no_second_operator_today`).
7. **What a school sees does not change.** A group invoice has no `tenant_id`, so the school's billing page (`/tenant/billing/invoices`, `core.current_subscription()`) and a dedicated host's billing summary never show it (it names the other schools). Consolidated school drafts are drafts, which schools never see. No school-chain audit copy is written for attach or detach (lead default; platform audit `group.school_attached` / `group.school_detached` carry the school as `subject_tenant_id`).
8. **Out of scope.** The group overview for the trust's own people (FA-09 part 2), group circulars (part 3), a group dedicated host (part 4, would amend ADR-0015), and any cross-school data. Nothing was added that reads a tenant table.

## Consequences

- One tax invoice per group and month, numbered in the same gapless series (CGST Rule 46), with a block of lines per school; partial and online payments work unchanged.
- Code that assumed `invoices.tenant_id` is always set had to accept `NULL` (operator invoice table and detail show "Group invoice"); the school-side queries filter by `tenant_id` and so exclude group invoices by construction.
- A school's own billing page shows nothing for a month billed through its group (the draft is never issued). Whether to show "billed through your group" is an owner question.
- Downgrade of `0123` is refused once a group invoice, group billing account or group payment exists.

## Open questions (product owner)

1. Group discount: percentage per extra school (the default), a flat band, or a negotiated price per group? Does it apply to AI bundles?
2. One-time fee for later schools of a group: full, reduced or waived?
3. Who is the data fiduciary in a trust: the trust or each school (affects the DPA template, ADR-0048)?
4. Should a school's billing page say "billed through your group"? Should attach and detach go into the school's own audit chain?
5. Should attaching a school (it changes who is invoiced) need a second operator?
