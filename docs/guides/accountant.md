# Accountant guide

English only; Telugu material is deferred ([ADR-0036](../adr/ADR-0036-english-first-telugu-hidden.md)).
All examples are synthetic. Start with the [common section](README.md#things-every-staff-member-should-know)
on signing in and "Confirm it's you".

The school is always the merchant: parents pay the school's own bank, UPI or Razorpay account.
SchoolOS never holds money. A receipt is never edited or deleted; mistakes are fixed by a
cancellation or refund that a **second person** approves.

## What your role can do

- **Fees** menu: **Collect fees**, **Receipts**, **Fee approvals**, **Daily collection**,
  **Fee dues**, **Reconcile UPI**, **Online reconciliation**, **Fee setup**.
- **School admin**: **Fee settings**, **UPI QR**, **Tally connector** and the plan and billing page.
- Approve concessions, cancellations and refunds that **someone else** asked for (confirm it's you).
- Ask the school about fees (numbers from the fee ledger).

You do not send WhatsApp reminders or payment links: the principal does that from **Fee dues**.
You cannot see student identity details beyond what fees need.

## 1. Start of year: fee setup

1. Open **Fee setup**. Under **Fee heads**, select **Add fee head** for each head (for example code
   TUI, name "Tuition fee"). A head marked **Taxable (GST)** is never collected with a SchoolOS
   receipt; invoice it in Tally.
2. Under **Fee plans**, select **New fee plan**. Choose the **Academic year** and **Class**, type
   each head's amount per instalment, name the instalments and their due dates, and choose the
   **Late fee** rule.
3. Select **Activate**. An active plan cannot be edited; changes are made with **New version**.
4. Select **Apply to class…**, check the **Preview of applying the plan**, then **Apply now**.
5. In **Fee settings**, set the receipt paper, the GST line and the reminder days. The paper can be
   A5, A5 twice (parent's and school's copy), A4, A4 cut in two with both copies, or an 80 mm
   receipt roll. Receipts already written keep the paper they were written on. On **UPI QR**,
   enter the school's UPI details so the counter can show a QR.

If a plan changes mid-year, make a **New version**, activate it, then **Propose differences**: each
student's change becomes an adjustment that a second person approves.

Before activating the new year's plans, open **Fee structure notice** on **Fee setup**. **Change
against last year** shows each class and head: new, removed, changed, the amounts and the change
in percent; increases above the school's review level (10% unless you type another value for the
view) are flagged. It is the school's own check, not a legal limit. **Print notice** gives one A4
page per class (heads, total for the year, instalments, late fee) for the notice board; a class
whose plan is still a draft is marked DRAFT.

## 2. Every day: the counter

1. Open **Collect fees**. Press **/** or **F2** for the search box.
2. Type at least two letters of the name or the admission number (for example SYN-0042).
   The parent's name beside each student tells two children of one name apart.
3. Check **What is due**. The amount starts with what is overdue, or the next instalment. Press
   **Up** for one instalment more, choose **Everything**, or type what the parent pays (advances are
   not taken).
4. Choose **Paid by**: **C** cash, **Q** cheque (number, bank and date), **B** bank transfer (bank
   reference), **U** UPI (the 12-digit UTR from the parent's phone), **D** card machine (the approval
   code on the slip, never the card number). When the parent paid cash in at the bank, choose **B**,
   tick **The parent paid cash in at the bank** and type the number and date of the pay-in slip.
5. **Where the money goes** uses the oldest due first; select **Change allocation** to change it.
   **Someone else brought the money, or a note** prints that person's name or a short note.
6. Select **Save and print**, then **P**: the print dialog opens by itself. Hand over the receipt,
   then **N** for the next student.

A parent asks for the bus, books or an ID card: select **Add a fee** below what is due, choose the
fee and collect it with the rest. (The fees come from **Add-on fees**.)

Brothers and sisters: open **One payment for the family**, change what is paid for each child and
save. **Print all receipts** prints them in one go. When one UPI payment covers all the children,
choose **Bank transfer** there and type the 12-digit UPI reference.

A cheque dated later is taken like any other. It waits in **Cheques** until its date; a cheque older
than three months is refused. When the bank returns a cheque, **Returned by bank** can also ask the
family for what the bank charged.

Somebody lost a receipt, or asks about one: type the number on it (the last digits are enough) in
**Receipts**. **More > Print a duplicate copy** prints it marked DUPLICATE.

## 3. Every day: close the day

1. Open **Daily collection** for today.
2. Check **By mode**, **By fee head** (tuition, bus, books: as the day book is written) and
   **By collector**, and the cheques against **Cheques to hand over**.
3. Select **Close day**. Type how many of each note you counted: SchoolOS says at once whether it
   agrees with the receipts. When it does not, write why. Say where the cash goes: the bank, the
   management or the safe. Counting here is optional.
4. Confirm. Select **Print (A4)** for the file: the count is on it. **Download day book (CSV)** gives
   it as a sheet. After closing, no more receipts can be dated today; payments go
   to the next day.

## 4. Concessions, cancellations and refunds

Ask (anyone with the permission):

- **Concession**: on the student's **Fee account**, select **Request concession**, choose an amount
  or a percentage and what it is for: one fee line, every instalment of a fee still to pay, or all
  fees still to pay. In the reason, say who agreed to it and when.
- **Adjustment**: **Request adjustment** on the fee account.
- **Cancellation**: open the receipt on **Receipts**, select **Request cancellation**, choose the
  reason and explain what happened.
- **Refund**: on the receipt, select **Request refund** and the amount.

Decide (you, or the principal):

1. Open **Fee approvals**.
2. Read the reason. Select **Approve** or **Reject**, and confirm it's you.
3. You cannot decide a request you made yourself.

Nothing changes on the account until the request is approved. An approved refund writes a refund
voucher today.

## 5. Dues and follow-up

**Due slips to send home**: in **Fee dues**, select **More > Print due slips to send home…**, choose
the class (or all) and the day, for example the next due date. Six slips come on one A4 sheet, with
a new sheet for each section for its class teacher. A student's **Fee account** prints one slip or
the whole **fee statement** (for a loan, an employer or the auditor) under **More**.

**Fee dues** lists overdue fees by student and class, with the oldest due date and the last payment.
Filter by class and print it for the principal. The principal can then **Send reminder** or
**Send payment link** on WhatsApp to the parents who agreed.

**Fee reports** answers month-end and year-end questions. Pick the dates (at most one year):

- **Collections**: what was collected by day, head, mode and collector. Cancelled receipts keep
  their numbers and are listed apart; refunds are taken off. Select **Print (A4)** for the file.
- **Demand and balance (DCB)**: for a school year, per class and section, what was charged,
  conceded, written off, collected and still owed, and the earlier years' dues still open.
- **Registers**: concessions, adjustments (write-offs show as "Written off by management"),
  cancellations and refunds, with who asked and who approved.
- **Ageing**: overdue amounts by how long they are overdue, earlier years in their own column.
- **Year-end pack**: everything above for a financial year in one ZIP for the auditor or the
  trust's CA, with a check that the receipt numbers have no gaps.

Downloads (CSV or Excel) ask you to sign in again with your second step and are recorded.
Typed reasons stay out of a register download unless you tick **Include typed reasons**.

**Fees before exams** (in the fees menu) shows, before a school exam or a board window, how many
students and families in each class owe fees, by how long, and what falls due before the exam.
Choose the exam, then **Print list for the accountant** (names and amounts) or **Print counts for
the principal** (numbers only). Earlier-year dues are shown apart. This is information only: fees
due never stop a child from sitting an exam or getting a hall ticket, report card or TC. Step by
step, with the principal's reminder wave: [fees before exams](fees-before-exams.md).

A student's fee accounts for every year are also on the student's record, on the **Fees** tab.

## 5a. UPI Autopay (monthly fees)

Only if your school uses online payments and has turned UPI Autopay on. The money goes from the
parent's bank account straight to the school's; SchoolOS never holds it.

1. Open **Fees > UPI Autopay**. Turn on **Offer UPI Autopay to parents**, then turn it on for each
   fee plan with monthly instalments.
2. The office gives the parent an Autopay link from the student's fee account (**Autopay** tab >
   **Make Autopay link**). The parent approves once in their UPI app.
3. Two days before each due date SchoolOS asks for the debit; the bank tells the parent at least
   24 hours before it takes the money. Each debit is at most ₹15,000 and never includes a late fee.
4. A paid debit gets a receipt in the usual series ("UPI Autopay (Razorpay)"). A failed debit is
   tried again up to 3 times; after that, collect the fee at the counter.
5. In the mandates list, **Pause**, **Resume** or **Stop Autopay** (with a reason). Only the parent
   can resume a mandate they paused in their UPI app.
6. If a parent paid at the counter after the bank was told, and the bank still took the money, the
   debit shows in **Online reconciliation** as "paid, not receipted": refund it.

## 6. Reconciliation

**UPI** (**Reconcile UPI**):

1. On **Bank statement**, choose the **Statement file** from the bank and select **Read statement**.
2. Open the statement with **Review**. SchoolOS proposes matches between credits and UPI receipts.
3. Tick the right ones and select **Confirm matches**. Receipts themselves are never changed.
4. For a credit with no receipt, use **Match receipt**, or **Not a fee** for interest or grants.
5. **UPI exceptions** lists UPI receipts not yet seen in the bank. Look into each one.

**Online payments** (**Online reconciliation**): payments made through the school's Razorpay
account become receipts by themselves. This page shows anything that needs a person.

**Fee financing partners** (**Fee financing**; only when the school has turned it on in
**Settings > Fees > Fee financing**). A partner such as Jodo, GrayQuest or LEO1 pays the school
and the parent repays the partner in EMIs. SchoolOS only records what the partner paid.

1. On the student's fee page, open **Fee financing** and select **Record financed payment**:
   choose the partner and tick the instalments and heads the partner will pay.
2. When the partner's settlement report arrives, open **Fee financing**, choose the partner and the
   **Settlement report** file and select **Read report**. Exact matches become receipts at once
   ("Paid through <partner>"). The partner's fee or subvention is shown as **Financing cost**.
3. **Needs review** lists lines that did not match, with the reason. Select **Match** to pick the
   financed payment, or **Not ours** with a reason. A wrong amount is never forced: check the
   partner's report.
4. If the partner takes a settlement back, select **Record clawback** on the financed payment.
   Another person approves it in **Fee approvals** like any cancellation.

## 7. Tally

If the school keeps accounts in Tally, the **Tally connector** page shows whether the office PC's
Tally edge agent is sending data and links Tally ledgers to students. The agent only reads Tally; it
never writes to it.

## 8. Ask the school

Ask, for example, "What is the total overdue for Class VII?" or "What does SYN-0042 owe?". The answer
comes from the fee ledger with **Sources**. "Not found in the school records you can access" means
there is no matching record you may see; SchoolOS does not guess.

## If something goes wrong

- "Today's collection is closed": the day was closed. Receipts start again tomorrow.
- "No student with a fee account matches": check the spelling or admission number; a new student may
  not have a plan applied yet (section 1, step 4).
- A receipt has the wrong amount or way of paying: never re-issue on top. Request a cancellation,
  wait for approval, then open the cancelled receipt and select **Write the right receipt at the
  counter**.
- The counted cash does not match: do not close the day. Check **By collector** and the receipts of
  the day first.
- "Someone else must decide this": you made the request; another approver must decide it.

## Cheat sheet (print this page)

**Accountant** · SchoolOS · synthetic examples only

| I want to… | Go to | Press |
|---|---|---|
| Take a fee | **Collect fees** | **/** or **F2** → search → **C/Q/B/U/D** → **Enter** → **P** → **N** |
| Find a receipt | **Receipts** | type its last digits → **Enter** |
| Send slips home | **Fee dues** | **More** → **Print due slips to send home…** |
| Close the day | **Daily collection** | **Close day** → type the notes → **Close day** → **Print (A4)** |
| Give a concession | student's **Fee account** | **Request concession** (someone else approves) |
| Cancel a wrong receipt | **Receipts** → receipt | **Request cancellation** |
| Refund | **Receipts** → receipt | **Request refund** |
| Approve a request | **Fee approvals** | **Approve** / **Reject** → your password → **Confirm** |
| See overdue fees | **Fee dues** | filter, print for the principal |
| Match UPI with the bank | **Reconcile UPI** | **Read statement** → **Review** → **Confirm matches** |
| Set up fees for the year | **Fee setup** | **Add fee head** → **New fee plan** → **Activate** → **Apply now** |
| Ask about fees | **Ask the school** | **Ask**, check **Sources** |

**Remember:** a receipt is never edited · two people for every concession, cancellation and refund ·
close the day only after counting · never type an Aadhaar number · leaving the desk → **Lock now**.
