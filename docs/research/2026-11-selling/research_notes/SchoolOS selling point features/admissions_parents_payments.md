# Revenue-adjacent and parent-facing features: admissions CRM, parent engagement, fee payments and financing, report cards (2025-2026)

All URLs accessed 2026-11-15. "Vendor claim" means self-reported marketing or a case study published by the vendor, not checked by anyone independent. Global benchmarks are marked [GLOBAL]. SchoolOS's existing features (fee ledger, receipts, WhatsApp via Meta Cloud API, read-only parent links, marks) are the baseline for judging what is new.

## 1. Admissions / enquiry CRM in India: capabilities, pricing levers and evidence of uplift

### Takeaway
Indian admissions CRMs (Meritto, ExtraaEdge, Edunext, Entab) all sell the same core: one inbox for enquiries from every source with the source tagged, automatic assignment to a counsellor, automated WhatsApp/SMS/email follow-ups, an online application with the registration fee paid in the form, and a funnel or source-ROI dashboard. Every uplift figure found comes from a vendor and most are from higher education or coaching, not K-12. The independent evidence (from global higher education) points to response speed and consistent follow-up as the main drivers.

### Cited Findings
- Meritto school CRM lists these enquiry sources: website forms, Facebook/Instagram, walk-ins and school visits, school connect programs and inbound calls. It uses WhatsApp for follow-ups and for a chatbot ("Niaa"). Enquiries are auto-allocated by round-robin, custom logic or interest. It has a counsellor mobile app, counsellor scorecards, automated WhatsApp/email/SMS drips, a drag-and-drop online application form, document upload and verification, interview scheduling in a parent portal, registration-fee payment (via Collexo: UPI, cards, net banking, no-cost EMI), 100+ dashboard widgets ("dashlets"), marketing ROI and channel attribution, and ERP integration. — [Meritto school CRM](https://www.meritto.com/school-crm-dom-lp-1-book-a-demo/)
- Meritto vendor claims: 1500+ schools, 5 crore+ parent enquiries managed, "3x faster admission cycles", "40% average drop in marketing spend", go-live in 2-4 weeks. The page names GD Goenka, Ryan International, Manav Rachna, Apeejay, Billabong and others as customers. The per-campus conversion rates in its dashboard mock-ups (for example DPS 88%/72%/61%) appear to be illustrative. — [Meritto school CRM](https://www.meritto.com/school-crm-dom-lp-1-book-a-demo/)
- Meritto rates 4.6/5 from 619 reviews on Capterra India. This is user-review signal, not outcome evidence. — [Capterra India via search](https://www.capterra.in/software/184015/extraaedge)
- ExtraaEdge vendor case studies (mostly higher education and coaching):
  - Grad-Dreams: +25% enrolments and +25% counsellor calling after moving off spreadsheets — [casestudies.com](https://www.casestudies.com/company/extraaedge/case-study/how-grad-dreams-streamlined-their-whole-admission-process-communication-with-extraaedge)
  - Unnati: +25% admissions — [casestudies.com](https://www.casestudies.com/company/extraaedge/case-study/how-unnati-streamlined-their-whole-admission-process-communication-with-extraaedge)
  - Annapurna College: lead-to-conversion from 2% to about 10% — [ExtraaEdge](https://www.extraaedge.com/case-studies/how-annapurna-college-of-film-and-media-achieved-4x-higher-conversions-with-extraaedge/)
  - myPAT: +30% lead conversion and -30% marketing cost — [casestudies.com](https://www.casestudies.com/company/extraaedge/case-study/how-indias-largest-online-test-prep-mypat-increased-their-lead-conversions-by-30-using-extraaedge)
- Entab CampusCare: multi-channel enquiry capture with unique IDs and source tagging, assignment to counsellors (automatic or manual). Search results did not show native WhatsApp capture. — [Entab blog](https://entab.in/entab-blog-enquiry-web.html)
- Edunext: inquiries from all admission sources in one place, WhatsApp/SMS/email messaging, bulk messages and automated reminders, configurable "admission journey" stages. Vendor claims "up to 40% faster response times". — [Edunext admission CRM](https://web.edunexttechnologies.com/theme/simply-landing/best-admission-crm-for-schools.php)
- Teachmint: no detail found on its own enquiry module. A third-party WhatsApp-tool guide lists native connectors for Teachmint, Toddle, Classera and LEAD School, which suggests WhatsApp capture is often a bolt-on. — [go4whatsup guide](https://www.go4whatsup.com/guides/whatsapp-for-education/)
- Standalone WhatsApp tools (for example Chakra Chat) capture leads from click-to-WhatsApp ads and offline sources and update lead fields from the conversation. — [Chakra Chat education](https://chakrahq.com/product/chakra-chat/industry/education)
- [GLOBAL] Finalsite Enrollment vendor claims: schools report +18% inquiries and +13% applications in year one. Its dashboard tracks inquiry-to-application conversion, selectivity and yield. — [Finalsite admissions](https://www.finalsite.com/enrollment-management-system/admissions)
- [GLOBAL] Finalsite says a 5-percentage-point gain in inquiry-to-application conversion can lift enrolment by about 10%. This is modelling, not measured outcomes. — [Finalsite blog](https://www.finalsite.com/blog/p/~board/b/post/how-to-grow-your-k-12-admission-funnel)
- [GLOBAL, independent, higher education] UPCEA Secret Shopper study (December 2025): 44% of inquiries got no response at all. The median response time was 3h18m and the mean 14h23m. — [UPCEA PDF](https://upcea.edu/wp-content/uploads/2025/11/Enrollment-Process-Review-Secret-Shopper-Analysis_December-2025.pdf)

### Inferences
- For an affordable school (one campus, one or two office staff doing admissions), the capabilities that pay for themselves are:
  1. **An enquiry register capturing every source** (walk-in, phone, WhatsApp click-to-chat, a web or Google form link), tagged by source, with sibling and referral fields.
  2. **Follow-up reminders and WhatsApp nudges** for each enquiry, with stages from enquiry to visit, test or interaction, offer, fee paid and admitted.
  3. **Conversion and source analytics**, plus a single step that turns an enquiry into an admission and creates the student record and the first fee invoice.

  Counsellor round-robin, ad attribution and chatbots are upmarket features (chains, higher education).
- SchoolOS's existing WhatsApp templates, ledger and Razorpay links make the step "enquiry to registration fee to admitted student to admission register entry" a natural differentiator. Standalone CRMs need an ERP integration for that step. It also lands the data once, in the admission register, which SchoolOS treats as the legal anchor.
- The uplift claims are not independently verified. The defensible pitch is "no enquiry goes unanswered or forgotten", backed by the UPCEA non-response data, rather than a promised percentage uplift.
- An online admission form is a parent-writes-back surface, so it falls under the owner's ADR and privacy-review constraint. A staff-entered enquiry register with outbound WhatsApp only avoids that for a first version.

### Gaps
- No independent K-12 India study of the conversion uplift from an admissions CRM.
- No published pricing for Meritto or ExtraaEdge school plans.
- Admission-test scheduling as a feature is only weakly evidenced (Meritto mentions interview scheduling).
- No sibling or referral tracking evidence found for any vendor.

## 2. Report cards and the Holistic Progress Card (HPC)

### Takeaway
HPC (NEP 2020, NCERT PARAKH templates; CBSE has a middle-stage card) is real but rolling out unevenly. Schools struggle with evidence collection, the documentation load and assessing subjective competencies, not with printing. Vendors sell teacher-app entry and digital publishing to parents, with optional printing. No independent evidence was found on how parents react.

### Cited Findings
- NCERT PARAKH published the HPC template for the secondary stage (August 2025, ISBN 978-93-5292-545-2). — [PARAKH HPC secondary PDF](https://parakh.ncert.gov.in/themes/parakh/hpc-files/cards-pdf/Holistic-Progress-Card-(Secondary-Stage).pdf)
- CBSE's middle-stage HPC covers cognitive, affective, socio-emotional and psychomotor domains. — [Gulf News](https://gulfnews.com/uae/education/uae-indias-cbse-expands-360-degree-report-cards-for-holistic-student-assessment-1.500334959)
- In the early stages the HPC is largely qualitative, with input from teachers, the child, classmates and parents. This was an older pilot announcement. — [OdishaBytes](https://odishabytes.com/cbse-to-introduce-holistic-progress-cards-pilot-run-in-august-says-board-secretary)
- Resource-strained schools struggled significantly with the documentation and with evaluating affective and psychomotor competencies without bias. Schools with higher parent engagement and lower teacher-student ratios adapted more easily. — [Sampark Foundation](https://samparkfoundation.org/blog/the-whole-child-on-one-page-decoding-the-holistic-progress-card/)
- Nagaland: teachers need training in assessment and HPC use. Connectivity in rural areas hinders digital HPC. — [Morung Express](https://morungexpress.com/hpc-in-nagaland-a-transformative-step-towards-holistic-student-assessment)
- West Bengal abruptly halted its holistic report card mid-year in 2024 and pushed it to 2025-26, which disrupted schools. — [Telegraph Edugraph](https://obeta.ttef.in/edugraph/news/west-bengal-schools-in-chaos-after-sudden-halt-on-holistic-progress-report-card-scheme-by-the-west-bengal-school-education-department/cid/2036357)
- Vendor offerings (claims):
  - Class ON: HPC generated from a Teacher App or a web admin panel — [Class ON](https://classonapp.com/solutions/holistic-progress-card)
  - Studybase: digital publishing to a parent app plus optional in-house printing — [Studybase](https://studybase.in/solutions/holistic-progress-card)
  - Schoollog: also markets HPC for CBSE schools — [Schoollog blog](https://blog.schoollog.in/blog/holistic-progress-card-hpc-for-cbse-schools)
- Individual schools are announcing HPC adoption, for example a school notice introducing HPC for Classes III-V from 2025-26. The date on that notice is inconsistent. — [Indian School Sohar notice](https://indianschoolsohar.com/z_uploads/evaluation/1744890327.pdf)

### Inferences
- SchoolOS already has subjects and marks, so a **term report card (A4 print-first, board formats) with digital delivery as a parent link plus a WhatsApp notification** is a short step. It is something every school must produce every term, which makes it table stakes rather than an add-on.
- The HPC differentiators would be:
  - a fast teacher entry grid for descriptors and rubrics, keyboard-friendly at 1366x768 per the SchoolOS UI rules;
  - template packs from PARAKH/CBSE that are versioned (like the disclosure format files);
  - self, peer and parent sections collected on paper and keyed in by staff, which avoids a parent write-back surface.
- Because state rollouts are inconsistent (WB, AP SCERT), configurable templates beat hard-coded ones.

### Gaps
- No independent data on how parents react to HPC versus marks-only cards, or on digital versus print preference.
- No AP-specific (SCERT or state board) HPC mandate or timeline found in this pass.
- No time-saved figures from anyone other than vendors.

## 3. Fee collection: reminders, UPI Autopay/e-mandate, partial payments and financing partners

### Takeaway
Fee-fintechs (Jodo, GrayQuest, LEO1 ex-Financepeer, plus Eduvanz/Propelld) offer EMIs to parents while the school gets the full fee upfront from a lending partner, often at "no cost" to parents because the school pays the interest subvention. They plug into ERPs through integrations: GrayQuest is live inside Digiicampus and Collexo/Meritto. No revenue-share terms are public. The RBI E-mandate Framework 2026 keeps AFA-free recurring debits at Rs 15,000 per transaction for general categories (education is not in the Rs 1 lakh list per one summary). Autopay therefore suits monthly or instalment fees, not annual lump sums.

### Cited Findings
- Jodo:
  - Jodo Cred gives parents monthly instalments while the school receives the full fee upfront. Jodo Flex can finance schools against Flex receivables — [Jodo](https://jodo.in/)
  - 5,000+ institutes and 2M+ students as of December 2025. The "Collect" product launched in September 2025. Jodo publishes no on-time rate or collection-days metric — [Jodo 2025 wrapped](https://www.jodo.in/blog/insight/jodo-2025-wrapped/)
  - Vendor case study (Maharashtra academy): Rs 150 Cr+ collected, 80,000+ transactions, routing to the right accounts with zero errors, most parents paying in under 2 minutes using a smart QR and payment page, WhatsApp/email to parents. It reports no collection-days figure — [Jodo case study](https://www.jodo.in/case-studies/how-a-maharashtra-based-academy-achieved-inr-150-cr/)
- Jodo via aggregator: rates from about 11.5-11.75% p.a. (2025-26, indicative). Zero-interest plans exist where the institution bears the financing cost. Disbursal goes to the school after the family consents. — [Propelld blog](https://propelld.com/site/blog/jodo-education-loan)
- GrayQuest:
  - Integrated inside Digiicampus, where parents apply in-app and payments reconcile there — [Digiicampus](https://digiicampus.com/blog/grayquest-integration-now-live-on-digiicampus/)
  - Collexo (Meritto) adds GrayQuest EMI as a payment method, and the institute gets paid upfront — [Collexo help](https://help.collexo.com/portal/en/kb/articles/introducing-emis-for-applicants-with-grayquest)
  - Mirae Asset is a lending partner for zero-cost EMI — [SiliconIndia](https://education.siliconindia.com/news/mirae-asset-teams-up-with-grayquest-to-ease-education-fee-payments-nwid-49477.html)
  - Revenue Rs 24.6 Cr in FY25 (+37%) with a net loss of Rs 35.1 Cr. Inc42 also shows a conflicting figure — [Inc42](https://inc42.com/company/grayquest/financials/)
- LEO1 (ex-Financepeer):
  - Zero-cost instalments, more than $100M financed and 3M students claimed (2025 interview) — [EducationWorld](https://www.educationworld.in/leo1-crosses-3-million-students-user-base-with-its-no-cost-fee-financing-solutions)
  - A "Fee Reimbursement Card" with a school, bundled with plug-and-play fee software — [SiliconIndia](https://www.siliconindia.com/news/startups/sanskar-the-gurukul-international-school-partners-with-rohit-sharmabacked-leo1-to-launch-fee-reimbursement-model-nid-234725-cid-19.html)
  - Coins credited for early payment worth Rs 8 crore in 2024 — [Business Standard (press release)](https://business-standard.com/content/press-releases-ani/leo1-reimburses-8-crore-leo1-coins-on-fee-payments-125022701003_1.html)
- Revenue share between fee-fintechs and ERP/SaaS vendors: **no public terms found.** One business-model profile lists "lending/financing partnerships" as a Jodo revenue line. — [Lapaas Voice](https://lapaasvoice.com/startup/jodo/business-model/)
- RBI "Digital Payments - E-mandate Framework, 2026" (circular dated 21 April 2026) covers cards, prepaid instruments and UPI. It requires:
  - AFA at registration; subsequent debits are AFA-free up to Rs 15,000;
  - Rs 1,00,000 for insurance, mutual funds and credit card bills (education not listed in this summary);
  - pre-debit notice at least 24 hours ahead and a post-debit notice;
  - the customer can modify, withdraw or opt out at any time;
  - grievance redressal, and no charge to the customer.
  - [Taxmann summary](https://www.taxmann.com/post/blog/rbi-e-mandate-framework-for-recurring-payments/)
- Conflicting claims of a Rs 25,000 or Rs 5 lakh education UPI limit appear in blogs, but no RBI or NPCI document confirms them. These may confuse the one-time UPI transaction limit (NPCI raised it for verified education merchants) with the e-mandate AFA threshold. Unverified. — [Billcut blog](https://www.billcut.com/blogs/upi-for-schools-and-fees-whats-changing)
- Fee-delay evidence (mostly old or local):
  - KAMS survey of 250 Karnataka schools: Rs 31.6 Cr of arrears from 36,655 defaulting parents (2019-20) — [The News Minute](https://www.thenewsminute.com/karnataka/survey-250-karnataka-schools-shows-over-rs-31-crore-fee-arrears-last-year-152587)
  - ISFC survey (2020): over 87% of budget private schools faced fee-collection challenges — [EducationWorld](https://educationworld.in/over-87-budget-private-schools-facing-challenges-of-fees-collection-survey/)
  - Innoviti vendor claim: payment failures cost schools 15-20% of revenue (unverified) — [Innoviti](https://old.innoviti.com/?p=30748)

### Inferences
- SchoolOS already covers reminders, receipts, payment links and matching. The new, high-value pieces are:
  1. **Instalment plans with partial payments and a dues schedule**, which SchoolOS may partly have via fee plans; check this against the fees module.
  2. **An integration with a financing partner** (Jodo, GrayQuest, LEO1), with the partner as merchant and lender, consistent with "SchoolOS never holds money". The school opts in, the partner settles the full fee to the school, and SchoolOS records it as a ledger receipt from a third party.
  3. Optionally, **UPI Autopay for monthly fees of Rs 15,000 or less** through the school's own payment gateway. The RBI 2026 rules (24-hour pre-debit notice, opt-out) can reuse the WhatsApp templates.
- Revenue share: the partner economics (subvention paid by schools, interest margin) suggest a referral or integration fee for each disbursal is negotiable, but this is speculative because no public terms exist. Any revenue share should be disclosed to schools.
- A financing integration sends parent and fee data to a lender. That needs a privacy review and DPDP purpose and consent handling, an ADR on the data shared (minimum fields: payer, amount, student reference, no Aadhaar), and the parent's consent captured on the partner's side.
- Evidence of collection-days improvement is essentially absent from both vendor and independent sources. The pitch should be "fewer manual follow-ups, instant receipts, upfront cash via partner", not a promised number of days.

### Gaps
- No public revenue-share or referral terms for Jodo, GrayQuest, LEO1 or Eduvanz with SaaS vendors.
- No reliable 2024-2026 data on collection-days or on-time-rate improvement.
- The full RBI 2026 circular was not read directly: its commencement date and whether e-NACH is covered still need confirming on rbi.org.in.
- Not researched in depth: Eduvanz's current school (K-12) presence.

## 4. Parent engagement: WhatsApp-first vs app, valued messages, PTM, transport, homework, read receipts

### Takeaway
The best-sourced Indian evidence says parents prefer WhatsApp (50% in a 3,000+ parent survey) and want weekly or monthly updates rather than daily noise. This supports SchoolOS's WhatsApp-first design over a parent app. Evidence for PTM scheduling, transport and homework features as paid differentiators was not found in this pass.

### Cited Findings
- K-12 Techno Services All India Parent Survey 2024 (3,000+ parents):
  - preferred channel: WhatsApp 50%, parent-teacher meetings 28%;
  - channels schools actually use: PTMs 31%, parent portals 22%, WhatsApp/SMS 22%.
  - [education21](https://education21.in/?p=8931)
- The same survey: 74% of parents want weekly or monthly updates, while 40% of schools message daily. — [Careers360](https://news.careers360.com/87-percent-parents-support-tech-integration-schools-28-restrict-usage-educational-purposes-study)
- Rocket Learning: in some geographies over 80% of parents in its WhatsApp classrooms responded at least daily. This is an operator observation from the low-income segment. — [Central Square Foundation](https://centralsquarefoundation.org/articles/the-untapped-potential-of-digital-classrooms-a-perspective-from-the-low-income-edtech-space)
- One report (unverified, vendor-linked research) claims app push notifications are opened 3.4x more than SMS. — [Devryon Research 2026](https://gleeful-whisper-cloud.lovable.app/research/state-of-school-erp-india-2026)
- [GLOBAL] ParentSquare / Hanover Research (October 2026, sponsored, 1,000+ parents): communication quality drives retention, enrolment and advocacy. Methodology not visible. — [K-12 Dive press release](https://www.k12dive.com/press-release/20261020-new-parentsquare-and-hanover-research-study-school-communication-shapes-wh/)
- [GLOBAL] ParentSquare earned ESSA Level III ("promising evidence") from a correlational LearnPlatform study (2022-23) contracted by ParentSquare. Posts and direct messages were associated with better school-family relationship outcomes. It did not measure enrolment. — [Learning Counsel](https://thelearningcounsel.com/articles/industry-news/parentsquares-family-engagement-platform-earns-essa-level-iii-certification/)

### Inferences
- Do not build a parent mobile app. WhatsApp plus read-only parent links matches stated parent preference and the cost constraints. Message quality and frequency control (digest rather than daily noise) is itself a selling point, given the 74% vs 40% gap.
- The "communication drives retention" claim (sponsored, but plausible) links parent engagement to revenue. Re-enrolment is the cheapest admission.
- **A report-card delivery message plus a PTM slot booking** is the most valuable next parent-facing flow. PTMs are parents' second-preferred channel (28%). Slot booking can use WhatsApp quick replies, which SchoolOS already uses for absence alerts, without a writable parent page. Whether quick-reply booking needs the ADR should be checked against the owner's constraint.
- Read and delivery receipts already come from the Meta delivery log. Surfacing "who has not seen the fee reminder or notice" to the office is a cheap win.

### Gaps
- No evidence found on PTM scheduling, transport GPS or homework diary as purchase drivers in India in this pass. Play Store review mining of Teachmint, Edunext and similar parent apps was not done.
- [GLOBAL] Not covered: ClassDojo, Seesaw and Classe365 specifics.
- No independent read-rate data for WhatsApp vs app vs SMS in Indian schools.

## Cross-area recommendation (for affordable AP private schools)
These rankings are inferences from the findings above.
1. **An enquiry register and follow-up pipeline, staff-entered, with outbound WhatsApp.** It runs enquiry to registration fee to admitted student, and the admission register entry is created in one step. It produces revenue directly and needs no parent write-back in its first version.
2. **Term report cards: print-first A4, delivered by parent link and WhatsApp.** Configurable HPC templates and a fast teacher entry grid come next, then PTM slot booking through WhatsApp quick replies.
3. **Instalment and partial-payment plans plus one fee-financing partner integration.** The partner is merchant and lender and the school gets the full fee upfront. An ADR and DPDP review cover the data shared. UPI Autopay is for monthly fees of Rs 15,000 or less.
