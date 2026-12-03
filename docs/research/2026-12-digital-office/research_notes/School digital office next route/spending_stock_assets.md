# The spending side of the school office: petty cash, purchases, vendors, contracts, stock, assets, repairs

Research date: 2026-12-03. Labels used below:

- **[primary]**: government or vendor's own page or document, opened and read.
- **[secondary]**: news, chartered accountant's or tax site, opened and read.
- **[search summary]**: seen only in a search result's summary; the page was not opened or refused automated reading. Check before quoting it to a school.

Bottom line for the writer: build one small thing well, an **expense voucher book with approval** (request, yes, bill photo, voucher, payment reference, petty cash float, duplicate-bill check, file for Tally and for the auditor). Add contract, rent and bill reminders on top of the existing expiry reminders. Then a simple asset register with yearly verification. Do not build a stock system, a uniform shop, vendor payments, GST or TDS filing, or an accounting ledger.

## 1. How do owners lose money or control on the spending side today?

### Takeaway
Documented Indian cases from 2025-2026 are mostly of one kind: **one trusted person could both create and release a payment**, with nobody matching it to an approval or work order, and it was found late, by an audit or by an outside alert. News evidence is strong for refunds, cheques and payments to unrelated parties. It is thin for petty cash, duplicate bills and missing assets in small private schools; those remain plausible but unproven and need pilot interviews.

### Cited Findings

**Cases (no names)**
- Mumbai school chain: a deputy manager (accounts) allegedly created 45 fake "fee refund" transactions for students who did not exist in the school's records, about Rs 1.44 crore, paid to two individuals and his own account. An internal audit exposed it; police complaint July 2025. [secondary] — [Taxscan](https://www.taxscan.in/top-stories/accountant-at-mumbai-school-siphons-off-144-crore-through-45-fake-refunds-fir-registered-1427480)
- Kendriya Vidyalaya, Rajkot (government-run, not private; published 19 Dec 2025): forged signatures on cheques and bank advice slips. About Rs 11.83 lakh went in one month to a firm that **had no contract or work order** with the school; at least eight payments to unrelated parties between April 2021 and August 2025. FIR covers about Rs 24 lakh; officials suspect over Rs 3 crore. Found because the regional office noticed unusual bank activity, not by the school. [secondary] — [DeshGujarat](https://deshgujarat.com/?p=270146)
- Private school near Pune: an accountant allegedly took about Rs 14.45 lakh of academic, pre-primary **and uniform** fees (January 2023 to June 2024), then Rs 2.44 lakh cash and **eight accounting registers and receipt books** from the director's office, and resigned. Found by internal audit. [secondary] — [The Bridge Chronicle](https://www.thebridgechronicle.com/amp/story/news/modak-international-school-accountant-misappropriates-school-fees-resigns-to-escape-detection)
- Jhansi, Uttar Pradesh (government school, October 2026): a cheque for school supplies allegedly altered from Rs 15,000 to Rs 2.15 lakh. Found through a village head's complaint. [secondary] — [Careers360](https://news.careers360.com/up-school-headmaster-arrested-for-embezzling-mid-day-meal-funds/amp)
- Mysuru, May 2026: management of a private institution filed an FIR against three people for alleged fraud and misappropriation; method not verified. [search summary] — [Deccan Herald](https://www.deccanherald.com/india/karnataka/mysuru/fir-filed-against-a-private-institution-in-mysuru-over-alleged-fraud-misappropriation-of-funds-3988478)

**Size of the problem in general (global, not Indian schools)**
- ACFE's 2026 study of 2,402 investigated cases in 143 countries and territories estimates that a typical organisation loses 5% of revenue a year to staff fraud; theft of resources (cash, inventory, ideas) was present in 90% of cases. The 5% is an estimate by fraud examiners, not a measurement. [search summary] — [ACFE report page](https://www.acfe.com/RTTN); [Accounting Today](https://www.accountingtoday.com/news/organizations-lose-5-to-fraud-each-year)

**Missing records**
- A sample audit report (general business, not a school) says no proper fixed-asset register was kept, so assets could not be verified, and recommends one. [search summary] — [Scribd sample report](https://www.scribd.com/document/744058401/Sample-Report)
- A chartered accountants' forum thread on schools says: check slips and bills for maintenance, electricity and furniture; check capital spending is not booked as running expense or the reverse; carefully verify the stock of equipment, stationery and furniture. [secondary, old, informal] — [CAclubindia](https://www.caclubindia.com/forum/internal-audit-checklist-schools-educational-institutes-78408.asp)

### Inferences
- A control that would have made the KV Rajkot and Mumbai cases visible early: every payment must point to an approved request, a known payee and a bill, and the owner sees "payments with no approval". It would not stop a person who forges signatures at the bank; say so when selling.
- Bank matching on the outgoing side is the only check that catches payments that never entered SchoolOS. SchoolOS has matching for incoming fee money; reusing it for debits is a later, valuable step (needs a design decision).
- The Pune case (registers carried away) is a concrete argument for records the leaver cannot take: append-only vouchers with bill photos, held outside the office.
- Today's practice in a 300 to 2,000-student school is probably a petty cash book, printed vouchers on a spike file, bills in a box file, approval by phone or WhatsApp to the correspondent, then monthly typing into Tally by a part-time accountant. This is our working picture, not sourced.

### Gaps
- No source quantifies petty cash leakage, duplicate vendor bills, or missing assets in Indian private schools. Ask 5 to 8 pilot schools: last month's voucher count, how approval happens, last asset count, whether a bill was ever paid twice.
- No Andhra Pradesh or Telangana spending-fraud case was found in the searches made.
- The education-sector breakdown in the ACFE 2026 report (billing schemes, small organisations) could not be read (file too large).

## 2. Which rules apply to the school's spending records?

### Takeaway
The strongest legal driver is new and dated. From tax year 2026-27 the trust or society keeps books under **Rule 187** and its auditor files **Form 112**, which has lists **by payee name, PAN and address** of cash payments above the Rs 10,000 daily limit and of payments with no TDS. The second driver, in Andhra Pradesh, is the fee regulator's power to call for books of accounts. Neither law demands software; both reward a school that has the payee, purpose, mode and bill for every payment.

### Cited Findings

**Trust or society: Income-tax Act 2025, in force from 1 April 2026**
- Income is tax-free if at least 85% of the year's regular income is applied or properly accumulated; a shortfall is taxable. Income applied for the benefit of related persons is taxed at 30%. Sections 332-355; the 2026-27 year is the first. [secondary] — [CAclubindia practitioner's map](https://www.caclubindia.com/articles/charitable-trusts-under-the-income-tax-act-2025-55349.asp)
- Section 341 counts a sum as application only if it is **paid** in the tax year **and** is allowable under sections 36(4) to (7) and 35(b)(i). [secondary, quotes the Act] — [aubsp, section 341](https://www.aubsp.com/income-tax-act-2025-section-341/)
- Section 36(4): more than Rs 10,000 paid to one person in a day other than through banking or online modes is disallowed (Rs 35,000 for goods carriage operators); exceptions are prescribed by rule. [secondary, quotes the Act] — [aubsp, section 36](https://www.aubsp.com/income-tax-act-2025-section-36)
- Section 35(b)(i): 30% of a sum on which TDS was due but not deducted, or not deposited in time, is disallowed. [secondary, quotes the Act] — [aubsp, section 35](https://www.aubsp.com/income-tax-act-2025-section-35/)
- **Rule 187, Income-tax Rules 2026** (replaces Rule 17AA). Keep: cash book, ledger, journal; copies of bills and receipts issued and original bills and receipts for payments; for each application of income the **amount, name and address of the payee and the object**; property records: immovable (nature, address, cost, registration papers) and movable (nature and cost); related persons' details and each transaction with them, with papers showing no undue benefit. **Electronic form is allowed.** Keep at the registered office, or elsewhere in India after a management resolution and written notice to the Assessing Officer within seven days. Keep for **six years** from the end of the tax year, longer if reassessment is open. [secondary, reproduces the rule] — [Taxheal, Rule 187](https://www.taxheal.com/rule-187-income-tax-rules-2026.html)
- **Form 112** is the single audit report replacing 10B and 10BB, under section 348 and Rule 188. [search summary of the Department's own pages, which refused automated reading] — [Form 112 notes](https://www.incometaxindia.gov.in/documents/d/guest/fn-112); [Form 112 FAQs](https://www.incometaxindia.gov.in/documents/d/guest/form-112-faqs)
- It is due one month before the return: for a return due 31 October, by 30 September. A return filed without it is defective. [secondary] — [Taxclue, Rule 188](https://taxclue.in/blog/rule-188-income-tax-rules-2026-npo-audit-report-form-112)
- Form 112, first half: whether Rule 187 books are kept; for "large" organisations, Schedule D (which records, whether on a computer, where kept) and Schedule K (application of income split into revenue and capital, **and electronic and other modes of payment**). "Large" means any one of: regular income above Rs 5 crore, foreign contribution above Rs 10 lakh, application outside India above Rs 10 lakh. [secondary] — [Taxclue, Form 112 part 1](https://taxclue.in/blog/form-112-income-tax-rules-2026-audit-report-of-registered-non-profit-organisation-parts-a-b-and-schedules-a-to-r/)
- Form 112, second half: **ZF** lists amounts disallowed for TDS failures, **ZG and ZH** amounts under sections 36(4) and 36(5) (the cash limit) with the **payee's name, PAN and address**; ZD-1 to ZD-10 cover related-person dealings (rent, salary, services, purchases); ZL-1 to ZL-3 cover TDS statements. [secondary; the same article notes that some letters in the form's notes do not match, so check the official form] — [Taxclue, Form 112 part 2](https://taxclue.in/blog/form-112-income-tax-rules-2026-audit-report-of-registered-non-profit-organisation-schedules-s-to-zl/)

**TDS thresholds, tax year 2026-27 (section 393)**

| Payment | Threshold | Rate |
|---|---|---|
| Contractors (repairs, housekeeping, security, AMC labour) | Rs 30,000 single or Rs 1 lakh in the year | 1% individual or HUF payee, 2% others |
| Rent of land, building, furniture | Rs 50,000 a month | 10% |
| Rent of plant and machinery | Rs 50,000 a month | 2% |
| Professional fees | Rs 50,000 in the year | 10% |
| Technical services | Rs 50,000 in the year | 2% |
| Purchase of goods | above Rs 50 lakh | 0.1% |

[secondary] — [TaxGuru, TDS 2026-27](https://taxguru.in/income-tax/income-tax-act-2025-tds-rates-thresholds-compliance-ty-2026-27.html). Business Today gives the same contractor figures [search summary] — [Business Today, 16 April 2026](https://www.businesstoday.in/personal-finance/tax/story/bt-explainer-tds-tcs-shake-up-decoding-new-tax-rates-codes-and-compliance-rules-525983-2026-04-16)

**GST**
- Services **to** a school up to higher secondary are nil-rated for transport of students and staff, catering, security, cleaning or housekeeping performed in the school, and admission or exam services (serial 66, Notification 12/2017). A vendor charging GST on these is an error the office can catch. The flyer is from 2017; later amendments to the entry were not checked. [primary, dated] — [GST Council flyer](https://www.gstcouncil.gov.in/sites/default/files/e-version-gst-flyers/GST_Education_Services.pdf)
- Uniforms charged separately from tuition: a commentary says the Kerala advance ruling authority treated them as a separate taxable supply even when the school makes them compulsory. Other voices argue that one inseparable package takes the tuition exemption. **Unsettled; a CA question.** [search summary; ruling itself not read] — [TaxTMI commentary](https://www.taxtmi.com/tmi_blog_details?id=849691); [TaxTMI forum](https://www.taxtmi.com/forum/issue?id=120448)
- From 22 September 2025: apparel 5% up to Rs 2,500 a piece and 18% above; notebooks nil. [search summary] — [West Bengal tax department presentation](https://comtax.wb.gov.in/GST/GST_PPU/Presentation_Recent%20Changes[56th%20GSTCM].pdf); [Busy rate table](https://busy.in/gst-rates/stationery/)

**CBSE**
- Affiliation Bye-Laws clause 6.3: accounts should be audited and certified by a Chartered Accountant, with proper statements kept under existing laws. [search summary of the CBSE page, which refused automated reading] — [CBSE bye-laws](https://www.cbse.gov.in/cbsenew/aff-bye-laws.html)
- A 2011 CBSE circular says no commercial shops for books or uniforms should run on campus. A later circular allowed a tuck shop for NCERT books and stationery, and a newer notice allows stationery at no more than the printed price. Schools are told not to force parents to buy from the premises or a chosen vendor. [search summary] — [CBSE circular 2011](https://www.cbse.gov.in/circulars/cir02a-2011.pdf); [SARAS circular on commercialisation](https://saras.cbse.gov.in/saras/Circulars/%5C2018-19Circular%5CCircular%5CCommercialisation.pdf); [Scroll](https://scroll.in/latest/862224/scroll_in)

**Andhra Pradesh**
- APSERMC Rules 2020: Rule 8(i) says each institution submits its proposed fee with documents and **books of accounts for scrutiny**; Rule 8(iv) has the commission weigh operating, administration and maintenance costs; Rule 7(iii) lets it visit and inspect. [secondary, reproduces the rules] — [AP Teachers, rules](https://www.apteachers.in/2020/05/ap-school-education-regulatory-and.html)
- The August 2021 fee order (read as G.O.Ms.No.53) asked a school seeking higher fees for **three years' audited accounts**, receipts and payments, bank reconciliation, and major expenditure heads such as electricity, stationery and lab consumables; the commission could call for day books, cash books and ledgers. It also said no student may be compelled to buy books, shoes or uniform from a particular shop, and uniforms may not change for five years. [secondary] — [AP Teachers, fee order](https://www.apteachers.in/2021/08/fixation-of-fee-rates-in-private.html)
- **That order is not in force.** The High Court set aside G.O.53 and 54 on 27 December 2021, said the State's fee power comes from Rule 8, and told the commission to notify afresh and collect information from every school. [search summary] — [LiveLaw](https://www.livelaw.in/news-updates/andhra-pradesh-high-court-strikes-down-govt-orders-fixing-fees-for-private-unaided-schools-based-on-geographical-location-188511); [Deccan Chronicle](https://www.deccanchronicle.com/nation/politics/281221/hc-revokes-two-gos-on-fees-for-private-schools-junior-colleges.html)
- A public interest petition on private school fees in AP was reported on 26 September 2026. It also alleges that schools make students buy books, uniforms, notebooks and shoes from the school at high prices. [secondary] — [Deccan Chronicle](https://www.deccanchronicle.com/amp/southern-states/andhra-pradesh/pil-filed-in-hc-seeking-regulation-of-private-school-fees-in-ap-1990892)
- Neighbouring Telangana: the school managements' association says G.O.Ms.91 (2009) allows on-campus book counters on a "no profit, no loss" basis, while local officers have ordered some shut. One side's position. [secondary] — [Telangana Today](https://telanganatoday.com/trsma-seeks-clarity-on-book-counters-in-private-schools)

### Inferences
- A payment entry form with these fields feeds the auditor directly: payee (name, address, PAN), purpose, expense head, capital or running expense, amount, mode (cash, cheque, UPI, NEFT), date paid, TDS yes or no and amount, related person yes or no, bill photo. That is most of Rule 187 for spending plus the raw list for ZG/ZH and ZF.
- Two warnings are worth more than any dashboard: "cash to this payee today passes Rs 10,000" and "payments to this payee this year pass the TDS limit: ask your accountant". Keep limits in a dated, sourced config file and word them as reminders, not tax advice (invariant 13).
- At 1,000 students and Rs 50,000 a year average fee, income is Rs 5 crore, the Form 112 "large" line. So the upper half of the target market gets the longer form. Arithmetic, not a survey.
- Cloud storage and the "place of books" rule: if SchoolOS holds bill photos only, the school's paper bills stay at the office and remain the legal originals. Do not tell schools to throw paper away. Ask a CA whether cloud records need the resolution and notice.
- AP fee scrutiny is possible but not scheduled. Sell the auditor's file on Form 112, not on a fee commission deadline.

### Gaps
- The official text of Rule 187, Form 112 and section 36 was not read: the Department's site refused automated reading. A person must check them before the limits go into a config file.
- No 2025-2026 CBSE circular and no current AP order on uniform or book sales was found.
- AP Education Act and G.O.Ms.No.1 of 1994 (registers and accounts a recognised school must keep) could not be opened.
- GST on AMC and repair services (commonly 18%) was not confirmed.
- ICAI's Technical Guide on Internal Audit of Educational Institutions exists (2010 and 2023 editions) but could not be opened; it is the best next reading for control wording — [ICAI industry guides](https://internalaudit.icai.org/industry-specific-internal-audit-guides/)
- Schools run by companies (section 8) or other legal forms have their own rules; not covered.

## 3. Where is the line with Tally?

### Takeaway
SchoolOS owns everything **before** the accounts entry: who asked, who said yes, the bill, the voucher, the cash float, the proof of payment. Tally owns the ledgers, GST, TDS returns, depreciation, bank reconciliation and the balance sheet. The bridge is the file import that already exists for fees.

### Cited Findings
- TallyPrime's "Docs by Ira" now creates purchase and other vouchers from PDFs and images, using AI. Vouchers stay as drafts until the accountant reviews them. One document per file, 3 MB limit, **no handwritten documents**, English only. [search summary of Tally help] — [Tally help](https://help.tallysolutions.com/tally/docs-by-ira/); [FAQ](https://help.tallysolutions.com/tally/docs-by-ira-faq/)
- It needs an active subscription and Release 7.1 or later. About 100 pages are free, then paid packs; pack price not found. Renewal of the subscription is listed at Rs 1,458 (Silver), Rs 4,374 (Gold) plus 18% GST. [search summary] — [Tally TSS page](https://tallysolutions.com/tally-software-services/); [quick tips](https://help.tallysolutions.com/docs-by-ira-quick-tips/)
- SchoolOS already exports fee receipts and refunds as a TallyPrime XML file that the accountant imports by hand, from closed days only, with a ledger mapping per school. The connector stays read-only (FR-TALLY-011 to 019 in `docs/03-TRD.md`; ADR-0032). [own repository, not a web source]

### Inferences

| Step | SchoolOS | Tally |
|---|---|---|
| Ask to buy, approve, compare quotes | Yes | No |
| Bill photo, vendor, duplicate check | Yes | Draft voucher from a printed bill |
| Petty cash float, daily cash count | Yes, tied to day close | Cash ledger total |
| Payment | Records mode, reference, proof; **never pays** | Payment voucher |
| TDS | Reminder and a list | Deduction, challan, return |
| GST | Stores the bill's GSTIN and tax as written | Returns, credit |
| Budget | Simple limit per head, "spent so far" | Full budgets if wanted |
| Assets | Where it is, who holds it, condition, yearly count | Cost, depreciation, block |
| Balance sheet, Form 112 | Supporting lists only | Books; the CA files |

- Do not compete with Tally on reading bills. Tally sells it, it needs a decision in SchoolOS (AI reading of scans is on hold), and typing five fields is enough. SchoolOS's edge is a kachcha or handwritten bill with an approval attached, which Tally's reader does not take.
- Extend the existing export to Payment vouchers for expenses: each expense head maps to a Tally ledger once; the SchoolOS voucher number goes in the voucher so a second import is spotted. Same "only closed days" rule.
- The accountant must not lose control: SchoolOS gives a file, the accountant imports and corrects in Tally. A read-only comparison ("SchoolOS says Rs 84,200 spent in November on repairs, Tally says Rs 91,000") would show spending that skipped approval. It needs the connector to read expense ledgers, which ADR-0032 excludes today, so it is a later decision.

### Gaps
- Whether current TallyPrime has voucher approval by a second person was not confirmed. Check this before claiming that Tally cannot do it.

## 4. Who sells this, at what price, and why do schools not use it?

### Takeaway
School ERPs already list indents, purchase orders, stock, assets and depreciation, often inside the base price. So "we have inventory" wins nothing. Business expense tools are cheap per user but know nothing about a school. I found no independent evidence of how many schools use either.

### Cited Findings
- **Schoolites**: separate stores for stationery, uniforms, books, lab, IT; barcodes; purchase order, goods receipt and invoice matching with an approval flow; issue to students billed to the fee ledger; depreciation and disposal log; uniform and book orders in a parent app. Included in the flat plan; no Tally mention. [primary, vendor claims] — [Schoolites inventory](https://schoolites.com/school-inventory-management-software). Price Rs 10 per student a month plus Rs 3,000 registration [search summary] — [Schoolites](https://schoolites.com/school-erp-software)
- **Entab CampusCare**: indents, head's or principal's digital approval, purchase orders, sale slips, expense against budget, asset life cycle with repairs and disposal, link to its own finance module. Price not published. [primary, vendor claims] — [Entab](https://www.entab.in/entab-blog-inventory-management.html)
- **Fedena, Vidyalaya, Teachmint** also list inventory or fixed assets; prices on listing sites conflict and are not reliable. [search summary] — [Fedena inventory](https://fedena.com/feature-tour/school-inventory-management-system); [Software Advice, Vidyalaya](https://www.softwareadvice.com/k-12/vidyalaya-profile/)
- Vidhya Aahvan lists Rs 5, 8 and 12 per student a month. [search summary] — [GoodFirms](https://www.goodfirms.co/software/vidhya-aahvan)
- **Zoho Expense India**: Rs 49, 99 or 199 per user a month (Rs 39, 79, 149 if paid yearly), plus GST, at least 5 users; petty cash and approval workflows from the lowest paid plan; a free edition exists. [primary] — [Zoho Expense pricing](https://www.zoho.com/in/expense/pricing/)
- **Happay, Volopay**: no public price; quote only. [search summary] — [FactoHR list](https://factohr.com/top-expense-management-software-india/); [Capterra comparison](https://www.capterra.in/compare/142384/1015865/zoho-expense/vs/volopay)
- **Vyapar**: about Rs 3,400 to 3,600 a year. **Marg ERP**: sources conflict, from Rs 4,800 to Rs 26,000 by edition. **TallyPrime Silver**: about Rs 22,500 one time. [search summary, third-party lists, mid-2026] — [IT for SMEs](https://itforsme.in/pricing/gst-billing-software-india); [G2 comparison](https://www.g2.com/compare/tallyprime-vs-vyapar)
- **Repair ticket tools** exist but target factories and large sites: Maintainly from USD 12 per user a month with asset QR labels. [search summary] — [Maintainly](https://maintainly.com/school-education-cmms)
- Reviews: one G2 reviewer of Entab names the many modules and the training they need as the dislike; a Teachmint reviewer says inventory became quick. Two reviews, not a pattern. [search summary] — [G2, Entab](https://www.g2.com/products/entab-school-erp-software/reviews); [G2, Teachmint comparison](https://www.g2.com/compare/fedena-vs-teachmint-g2)

### Inferences
Why schools probably do not use it (hypotheses to test in pilots, not findings):
- Stock modules need every item and every issue entered. The storekeeper is a peon or a clerk with three other jobs; after one missed week the count is wrong and the register wins.
- The person who loses control (owner) is not the person who does the typing (clerk). Only a step the owner himself touches, "approve on the phone", keeps the clerk honest and the record complete.
- Business tools charge per user and assume staff claims, cards and travel. A school has one cash box, 20 to 40 vendors and perhaps 50 to 200 vouchers a month.
- Some owners will not want every payment recorded. This is a real adoption limit. SchoolOS must never offer a "hidden" or editable mode; vouchers are cancelled with a reason, never erased.

Price thinking: include the voucher book in the base plan. Competitors bundle it, and Zoho's floor for five users is about Rs 2,340 to 2,940 a year before GST (39 or 49 x 5 x 12). It is worth more as a reason for the owner to open SchoolOS every day than as an add-on.

### Gaps
- No usage data for inventory modules in Indian schools; no independent accountant interviews found.
- Marg and Vyapar were checked for price only, not for how schools use them.

## 5. What should SchoolOS build? Idea by idea

### Takeaway
Build now: voucher book with approval and petty cash (A), auditor's file (B), contracts, rent and bills reminders (C). Next: asset register and yearly count (D), repairs list (E). Small later additions: quotations and budget limits (F, G). Never: stock system for everything, uniform shop, vendor payments.

### Cited Findings
Legal and market facts used in this section are the ones cited in sections 1 to 4; the three that carry the priority are:
- Rule 187 wants payee name, address and purpose for every application of income, and accepts electronic records — [Taxheal](https://www.taxheal.com/rule-187-income-tax-rules-2026.html)
- Form 112 lists cash payments over the limit and TDS failures payee by payee — [Taxclue](https://taxclue.in/blog/form-112-income-tax-rules-2026-audit-report-of-registered-non-profit-organisation-schedules-s-to-zl/)
- A large payment went to a firm with no contract or work order, and nobody at the school noticed — [DeshGujarat](https://deshgujarat.com/?p=270146)

### Inferences

Everything below is our judgement. Frequencies and "done today" are our working picture unless cited above. Sizes: S about 1 to 2 weeks, M 3 to 4, L more.

**A. Expense voucher book with approval and petty cash. BUILD NOW. Size M.**
- *In the school's words:* "Sir, plumber is asking 3,500, shall I give?" and "Where is the bill for that?"
- *Who, how often:* clerk or accountant, several times a day; principal or correspondent approves; cash counted daily.
- *Today:* petty cash book, printed voucher pads, spike file, phone or WhatsApp yes, Tally typed later.
- *What goes wrong:* no proof of who agreed; the same bill paid twice (cash in April, cheque in May); bills lost before audit; cash over the daily limit; payee details missing at year end. Evidence: section 1 for payments without a work order; duplicates unproven.
- *Law:* Rule 187; sections 36(4), 35(b)(i), 341; Form 112 (tax year 2026-27 onward).
- *Who sells:* Zoho Expense, Happay, Volopay; ERP expense modules.
- *Better here because:* maker-checker, roles, append-only numbering, day close, cancellation with reason, weekly owner's brief and Tally export already exist for incoming money. Adding money out makes day close true: opening cash + fees in cash - bank deposit - cash paid out = cash in the box. No expense tool can do that, because it does not know the fees.
- *Smallest version:* (1) request: what, for whom, how much, photo; (2) approval on the phone with a limit per role, e.g. up to Rs 2,000 the principal alone, above it the correspondent; the requester can never approve his own; (3) voucher with a gap-free number, A4/A5 print with space for the receiver's signature; (4) payment mode and reference typed in; (5) float top-ups and a count; (6) payee list with address, PAN, GSTIN, related-person tick; (7) warning on same payee + same bill number, or same payee + same amount within 45 days; (8) warnings for the cash limit and TDS limits; (9) "paid without approval" list in the weekly brief; (10) emergency path: pay first, approve within a set time, shown as such.
- *Risks:* payees are sometimes individuals, so their PAN, address and phone are personal data (encrypt, restrict, add to privacy record classes); **bill photos can carry an Aadhaar number, so the masking rule applies to uploads**, and wage slips must not be used to build payroll by the back door; salary is out of this book. Bank account numbers of vendors: do not store, SchoolOS does not pay. Support load: "I entered the wrong amount" (cancel and re-enter only). Reputation risk if owners ask for deletions: refuse.

**B. The auditor's file. BUILD NOW, with A. Size S.**
- *Words:* "The auditor has come, take out all the bills."
- *Who, how often:* accountant, yearly (audit report due 30 September when the return is due 31 October), sometimes quarterly.
- *Today:* box files and a week of searching.
- *Law:* Form 112, Rule 187, CBSE clause 6.3; AP Rule 8(i) if a fee scrutiny comes.
- *Who sells:* nobody found selling this as a school product; the CA's own staff do it.
- *Better:* date-range export: voucher list by head, capital or running, electronic or other mode; list of cash payments above the limit by payee with PAN and address; payees above a TDS limit with or without TDS noted; related-person payments; vouchers with no bill; asset additions; zip of bill photos named by voucher number. Reuse the existing read-only auditor role and fee period reports.
- *Risks:* must be headed "supporting list, not the audit report". Coverage only counts what was entered; show the first date of use.

**C. Contracts, rent and monthly bills reminder. BUILD NOW. Size S to M.**
- *Words:* "Generator AMC expired in June, nobody saw"; "current bill last date is today."
- *Who, how often:* clerk monthly; owner at renewal.
- *Items:* building rent or lease, AMC for lift, generator, RO plant, CCTV, computers, fire extinguisher refilling, buses' outside service, internet, electricity, water, property tax, insurance, housekeeping and security contracts.
- *Today:* wall calendar, vendor's phone call, memory. *What goes wrong:* late fee, disconnection, paid AMC with no visits made. No source found for how often.
- *Law:* none for AMC as such; fire and water certificates already sit in the compliance register and some depend on these contracts. TDS on rent and contractors applies.
- *Who sells:* maintenance tools, ERP add-ons.
- *Better:* the expiry-reminder engine, document store and "Ask the school" exist. Add a contract type with vendor, amount, period, notice date, promised visits and a visit tick. One tap turns a due bill into a request in A. Link "fire extinguisher AMC" to "fire NOC".
- *Risks:* reminder fatigue; keep one weekly digest. Never store online-portal passwords.

**D. Asset register and yearly verification. BUILD SECOND. Size M.**
- *Words:* "How many projectors do we have, and where is the third one?"
- *Who, how often:* clerk adds when bought; a two-person team counts once a year, usually in summer holidays.
- *Today:* dead-stock register, or only a figure in the CA's depreciation sheet.
- *What goes wrong:* cannot tell what was bought, moved, broken or taken; auditor cannot verify (evidence is general, section 1).
- *Law:* Rule 187 wants nature and cost of movable property and fuller details of immovable property. No rule found that obliges a private school to do a yearly physical count; it is an audit good practice. UDISE+ and the CBSE disclosure ask for counts of rooms, computers and similar items, so one register could pre-fill the office's sheet (exact fields to be mapped).
- *Who sells:* most ERPs (Schoolites, Entab, Fedena list it).
- *Better:* an asset starts from an approved voucher marked "capital", so nobody types it twice, and it keeps its bill. Yearly count: pick a room, tick found, missing, broken on a cheap phone; second person confirms; signed A4 list; write-off needs approval with reason. Staff leaving: "items in this person's name". QR stickers optional.
- *Keep out:* depreciation, barcode printers, counting every bench. Use group lines ("60 benches, Block A").
- *Risks:* the first listing is heavy; offer Excel import and a "start from this year" option.

**E. Repairs and complaints list. LATER, right after D, or a pilot wish. Size S.**
- *Words:* "Class 7B fan is not working, told the office three times."
- *Who, how often:* any teacher reports; clerk assigns; daily.
- *Today:* WhatsApp group, verbal. *What goes wrong:* forgotten, done twice, no link to the bill.
- *Law:* safety angle only; safety drills and checks log already exists, and a failed check should open a repair.
- *Who sells:* maintenance tools, form builders.
- *Better:* reuse the circular-to-task engine; photo, room, status, cost through A; unsafe items flagged to the principal.
- *Risks:* becomes a complaints box about people. Limit to places and things; no student names.

**F. Quotations. LATER, as a step inside A. Size S.**
- *Words:* "Take three quotations." Above a limit the school sets, attach two or three quotes, pick one, write why. Yearly for paint, furniture, computers, uniforms supplier.
- *Law:* no rule found that obliges unaided private schools to take quotations. Good evidence when the vendor is a related person (Rule 187 wants papers showing no undue benefit).
- *No* tenders, vendor login, or price comparison engine.

**G. Budget per head. LATER. Size S.**
- *Words:* "How much have we spent on maintenance this year?" First give spent-so-far by head and month (comes free with A). After one year of data, let the owner set a yearly limit and warn at 80%. Full budgets stay with Tally and the CA. *Law:* AP fee scrutiny weighs running and maintenance costs, so a three-year view by head is useful then.

**H. Stock register. NOT NOW; at most a small counted list later. Size L if done fully.**
- *Words:* "Chalk and paper are over again." *Who, how often:* peon or clerk, daily issues.
- *Today:* stock register, rarely up to date (our view).
- *Law:* auditors verify stock where it matters; no rule found requiring software.
- *Who sells:* every ERP, often free in the plan.
- *Why not:* needs perfect daily entry, has low money value (paper, chalk), and gives us no joining advantage. The old answer stands. The purchase voucher already shows how much was bought.
- *If pilots insist:* 20 to 50 chosen items, receive and issue, monthly count, low-stock nudge into A. **Exception worth a check:** printed blank TC and certificate stationery and receipt books, where serial control matters.

**I. Sale of uniforms, books and stationery. NEVER as a shop; fees side only.**
- *Words:* "Uniform amount collected, how many sets given?" Yearly rush, May to July.
- *Today:* counter with a bill book or a vendor's stall. *What goes wrong:* cash outside the fee system (uniform money was part of the Pune case); sizes; returns.
- *Law:* CBSE restrictions, AP petition of September 2026, unsettled GST on separately charged uniforms. A shop inside SchoolOS would make the practice more visible and put our name on it.
- *Who sells:* Schoolites and others, with parent ordering; Vyapar and Marg for the counter.
- *What we may do:* optional fee add-ons already cover books and other charges (`fees/addons.yaml`). At most add a "given on" tick and a list "paid but not given" (S), never compulsory. No size stock, no parent ordering, no GST invoice. Partner or outside billing app for the rest.

**J. Paying vendors, company cards, UPI pay-out. NEVER.** SchoolOS never holds or moves the school's money. Record the reference only. **K. GST and TDS returns, depreciation, balance sheet. NEVER**; Tally and the CA. **L. AI reading of bills. WAIT** for the owner's decision on scanned documents; Tally already sells it for printed bills.

**Order and effort (our estimate):** A + B about 5 to 6 weeks including the Tally Payment-voucher export; C 2 weeks; D 3 to 4 weeks; E 1 to 2 weeks. Release A in time for a full April-to-March year: live by **March 2027**, so the first complete year (2027-28) is clean. Part-year 2026-27 use already helps the first Form 112 season (audit reports due around September 2027).

**Sale line for owners:** "No rupee leaves the office without your yes, and every bill is found in ten seconds." Do not promise that it stops theft.

**Questions for 5 pilot schools before building**
1. Vouchers last month, number of vendors, size of the cash float?
2. Who says yes, for what amount, and by what channel? Would the correspondent open a phone page for it?
3. Who types into Tally, how often, and would they accept an import file?
4. What did the auditor ask for last year that took more than a day?
5. Did anything go missing or get paid twice in the last two years?
6. Is the building rented from a trustee or a relative (related-person papers)?

**Decision points for an ADR:** new module name and database schema; whether approval limits are per role or per person; whether the requester/approver split can be relaxed in a school with one office person (recommended: never, the owner approves by phone); retention of bills (at least six years after the tax year, longer if reassessment is open) against privacy erasure; whether outgoing bank lines may be matched.

### Gaps
- No pilot school has confirmed demand. The priority above rests on law, reported cases and fit with what exists, not on requests counted from customers.
- The effort figures are estimates made without reading the fee module's code in depth.
- UDISE+ and CBSE disclosure fields that an asset register could fill were not mapped.
