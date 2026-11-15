# ADR-0063: Fee financing partners: SchoolOS records the partner's settlement, nothing more

| Field | Value |
|---|---|
| Status | Accepted (lead, 2026-11-15; owner may revisit; docs/14 D89, PO to confirm). A privacy review is a release gate for any future data sharing with a partner |
| Date | 2026-11-15 |
| Deciders | Lead engineer |
| Amends / supersedes | Extends [ADR-0042](ADR-0042-fee-ledger-receipts-and-payment-links.md) (fee ledger and receipts): a new receipt mode `financing` and a new cancellation reason `financing_clawback`. No change to ADR-0042's rules (append-only ledger, gap-free receipts, maker-checker for reductions, the school is the merchant, SchoolOS never holds money) |

## Context

Indian private schools increasingly let parents pay the year's fee through a fee financing partner (Jodo, GrayQuest, LEO1 and others; selling-point research 2026-11, rank 11, and `research_notes/.../admissions_parents_payments.md`). The partner pays the school upfront, keeps a fee or a subvention (the school's cost of offering the EMI, often "0% EMI" to the parent), and the parent repays the partner in monthly instalments. Today the accountant enters the partner's settlement as a bank transfer receipt by hand, splits the subvention off in Tally, and loses track of which students are financed, which settlements arrived and what the scheme costs the school.

Three ways to support it:

- **A. Integrate with the partners** (send the student's fee and the parent's details, receive approvals and the EMI schedule). This shares children's and families' data with a lender, makes SchoolOS part of a credit decision, and needs a contract and a privacy review per partner.
- **B. Show the EMI schedule to parents** from the partner's data. The schedule is the partner's product and record; SchoolOS would be repeating, and possibly contradicting, a lender's statement.
- **C. Record only the settlement.** The parent applies with the partner directly (as today); the school records what it expects a partner to settle and, when the partner's settlement report arrives, SchoolOS posts it as a receipt.

## Decision

1. **Option C.** The partner is the merchant and the lender for the EMI. SchoolOS **never lends, never holds money, never scores or rates a family** (invariant 14: children's data is not used for credit), and in this wave **shares no data with any partner**: no API, no export to a partner, no parent contact details. The parent applies with the partner directly. A future integration that sends any data to a partner needs its own ADR and a **privacy review as a release gate**.
2. **Per-school switch, default off** (`fin.financing_settings.enabled`; settings route `fee.manage`). Off: every write answers 404 `financing_off`; records already made stay readable.
3. **Partners per school** (`fin.financing_partners`) from a versioned catalogue (`app/fees/financing.yaml`: Jodo, GrayQuest, LEO1 and Other, every entry `verified: false`), with a free settlement account reference the school types ("Current account ending 4321"); never a full account number is asked for.
4. **Financed payment** (`fin.financed_payments`; `fee.collect`): for one student fee account, the instalments and heads a partner will settle (each due now for at least its amount, collectable heads only, never two awaiting financed payments on one line) and the partner's own reference for the student. Nothing is posted until the partner settles; an awaiting one can be withdrawn.
5. **Settlement -> receipt.** A settlement (typed from the partner's advice, or one line of an uploaded settlement report; `fee.reconcile`) gives: what the partner paid the school (`amount`) and the partner's fee or subvention kept back (`deduction`). It posts one **ordinary gap-free receipt** for `amount + deduction` (the parent's fee is paid in full) with mode `financing` and `mode_details.method = financing:<partner key>`, its allocations and `payment` ledger entries as any receipt (ADR-0042). The receipt is dated the day it is recorded (the day must be open, FR-FEE-019); the partner's settlement date and reference are kept on the receipt and the line.
6. **The subvention is the school's expense, not a concession.** `deduction` goes to `fin.financing_cost_entries` (append-only), never to the student's fee ledger: it never changes what the parent owes and never appears as a concession. The Tally receipt voucher of a financing receipt is Dr the settlement ledger (`amount`), Dr the fee financing cost ledger (`deduction`), Cr the party (`amount + deduction`) (FM-03).
7. **Matching, never forcing.** A report line settles the one awaiting financed payment of the same partner with the partner's id for the student or, failing that, of the student with the line's admission number, only when `amount + deduction` equals the financed amount and every financed line is still due. Everything else waits in a **needs-review queue** with its reason (no student, several students, no financed payment, amount differs, no longer due, ...). A person matches a line (the same checks; a mismatch is refused, 409) or ignores it with a reason code. Each partner reference is stored once (`UNIQUE (tenant_id, partner_id, reference)`): re-uploading a report posts nothing twice.
8. **Clawback** through the existing cancellation maker-checker: `financing_clawback` (financing receipts only) is requested by `fee.reconcile`; another holder of `fee.receipt.cancel` approves; the approval writes the `payment_reversal` entries (ADR-0042) and one `subvention_reversal` cost entry in the same transaction. A financing receipt is **never refunded to the parent** (409 `refund_through_partner`): the money came from the partner.
9. **Parents** see "Paid through <partner> (EMI with partner)" on the receipt page and PDF; no EMI schedule, no subvention.
10. **Reports**: financed amounts per month, the financing cost and its reversals, clawbacks, unmatched settlement lines and financed payments still awaited (view: `finance.read`, `fee.reconcile`, `fee.manage`; CSV: `fee.report` with step-up, audited).
11. **No new permission.** `fee.manage`, `fee.collect`, `fee.reconcile`, `fee.receipt.cancel` and `fee.report` cover it; nothing changes for `sync_system_roles`.

## Consequences

- Good: the office records partner settlements in minutes, the parent's fee shows paid in full, the scheme's cost is visible per month and goes to the right Tally ledger, and nothing about a family leaves SchoolOS.
- Good: the receipt, ledger, day close, cancellation and Tally rules of ADR-0042 apply unchanged; a new mode reuses them.
- Cost: a seventh receipt mode in every mode list (reports, Tally mapping, labels); a second "cost" ledger (`fin.financing_cost_entries`) beside the student ledger.
- Risk: the catalogue names and the report columns are `verified: false` until a pilot school's real report is seen; an unreadable report is refused with row numbers (nothing half-imported) and anything that does not match goes to review.
- Not done: no partner API, no EMI schedule, no reminders about EMIs (the partner's business), no bank matching of the net settlement (a later wave may confirm the net credit against the bank statement, FM-08).

## Owner questions

- Should the receipt be dated the partner's settlement date instead of the day it is recorded (that day may already be closed)? Default: the day it is recorded.
- Should a financed payment be allowed for an instalment not yet charged (a whole year financed upfront before the plan is applied)? Default: no, only what is due now.
