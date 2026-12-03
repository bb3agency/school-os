# AI and automation for the school's digital office

Researched 2026-12-03. All URLs were accessed that day unless noted. Labels used:
- **[vendor]**: a seller's own claim, not independently checked.
- **[estimate]**: my own calculation or judgement, with the assumptions shown.
- **[unverified]**: could not be confirmed from a primary source.

Exchange rate: Rs 95.97 per USD (the rate in SchoolOS `models.yaml`). The reference school has about 1,000 students, with one clerk, one accountant, a principal and an owner. Builds on FA-01 to FA-13 in `docs/research/2026-11-features/ai-platform.md` and on `docs/research/2026-11-selling/.../ai_features.md`; those are not repeated.

**Five points the report should not miss**
1. **The Mumbai model plan has a gap.** Google's current model pages list Gemini 3.5 Flash and 3.5 Flash-Lite in `asia-south1` only under Provisioned Throughput (reserved capacity on a fixed term), not under Standard pay-as-you-go. SchoolOS costs and ADR-0033 assume pay-per-token in Mumbai. This affects every AI feature, not only scans. See the cost section.
2. **The best office gains do not need a model.** A "today" list, search, fixed rules and letter templates save much of the time with almost no harm.
3. **The best AI job is paper in: task, letter entry or bill draft out**, checked by a person. It needs the scanned-document decision (D2).
4. **Printed English can be read well enough for a person to check. Handwritten Telugu cannot be promised.** No public benchmark of current Gemini on handwritten Telugu was found.
5. **Telugu meeting recordings are not ready.** In the only 2026 multi-system benchmark found, the best Telugu word error rate was 33%.

## What do comparable products do now, and what really saves time?

### Takeaway
The products have converged on the same jobs: draft a message, find and summarise, answer from records, read a receipt, and write meeting notes. Independent trials support written drafting, summarising and finding information. They show small gains for a single e-mail, mixed results for meeting notes, and poor results for spreadsheets and scheduling. No independent study of AI in an Indian school office was found.

### Cited Findings

**Independent evidence (UK government trials of Microsoft 365 Copilot)**
- Department for Work and Pensions (published January 2026): 1,716 licence holders compared with 2,535 non-users. Average saving was 19 minutes a day. By task, in minutes a day: searching for information 26, writing e-mail 25, summarising 24, producing written material 20, transcribing or summarising meetings 9. The data is self-reported, licences went to keener staff, there was no baseline, and for some users checking cancelled out the saving. — [GOV.UK, DWP evaluation](https://www.gov.uk/government/publications/an-evaluation-of-dwps-microsoft-copilot-365-trial/an-evaluation-of-dwps-microsoft-365-copilot-trial)
- Department for Business and Trade (2025 diary study plus observed tasks). Adjusted mean hours saved per task: drafting a written document 1.3, summarising research 0.8, meeting notes 0.7, searching 0.7, **writing an e-mail 0.2**, presentations 0, **scheduling minus 0.6**. In observed sessions, Copilot users did Excel analysis more slowly and worse than non-users. The study found no evidence that time savings had led to better productivity. 22% of respondents noticed hallucinations, 43% did not, 11% were unsure. — [GOV.UK, DBT evaluation PDF](https://assets.publishing.service.gov.uk/media/68adbe409e1cebdd2c96a19d/dbt-microsoft-365-copilot-evaluation.pdf)
- Cross-government trial with 20,000 staff: 26 minutes a day, self-reported. 17% reported no saving. — [GOV.UK findings report](https://www.gov.uk/government/publications/microsoft-365-copilot-experiment-cross-government-findings-report/microsoft-365-copilot-experiment-cross-government-findings-report-html)
- English teachers: AI use soared in 2026 but had little effect on working hours (headline and search summary only; article not opened). — [Tes](https://www.tes.com/magazine/news/general/teacher-use-ai-soars-little-impact-working-hours)
- AI note-takers: Ontario's Auditor General found inaccuracies in notes from most approved AI scribe vendors, including wrong and invented information (health care, not schools; search summary, report not opened in full). — [Auditor General of Ontario, 2026](https://www.auditor.on.ca/en/content/specialreports/specialreports/en26/2026_AI_EN.pdf)

**School back-office products**
- **Arbor (UK).** Ask Arbor finds student and staff records, answers attendance questions, drafts e-mails, makes PDFs, and can also record absences and book rooms. It cannot export Excel or CSV. The help page does not say whether the user must confirm an action. — [Arbor support](https://support.arbor-education.com/hc/en-us/articles/30750363843869-Ask-Arbor)
- Arbor also has suggested e-mail and SMS text, a student summary, an inspection companion, and Auto Absence, which turns parent voicemails into *pending* absence notes. Auto Absence is always a paid add-on. Other features draw on a monthly free credit allowance and pause when it runs out. — [Arbor AI overview](https://support.arbor-education.com/hc/en-us/articles/35404957784989)
- Arbor claims 70 minutes a week saved per staff member from AI, more than 1 million chats, 60,000 student summaries and 55,000 absences processed in three months. **[vendor]**. Method not explained: this page says "9,956 schools" were surveyed, while [its ROI page](https://arbor-education.com/blog-cost-time-value-the-roi-report-2025/) says 9,956 *users*. — [Arbor, year of AI in numbers](https://arbor-education.com/blog-the-year-of-ai-in-numbers/)
- **Finalsite (US)** sells Ask AI, a website chatbot for families' questions. **[vendor]** — [Finalsite](https://www.finalsite.com/blog/p/~board/b/post/k-12-chatbot-school-mvp)
- **PCR Educator (US)** launched admission e-mail drafting in early 2026 that uses the enquiry stage and past messages; staff decide when to send. **[vendor]** — [PCR Educator](https://www.pcreducator.com/ai---human-in-the-loop/64784)

**General office suites**
- **Microsoft 365 Copilot in India:** Business Standard with Copilot is listed at Rs 1,955 per user per month, paid yearly, GST extra (search summary of Microsoft's page). — [Microsoft India](https://www.microsoft.com/en-in/copilot/pricing/business)
- **Google AI Pro for Education:** USD 20 per user per month on an annual plan, USD 24 flexible, users aged 18 and over. No rupee price found. — [Google Workspace help](https://knowledge.workspace.google.com/admin/generative-ai/workspace-with-gemini/ai-pro-for-education)
- **Zoho Expense:** receipt scanning in every plan, with 20 scans per user a month on the free plan, 200 on Standard and 1,000 on Premium. India list shows Rs 149 per user a month paid yearly (Rs 199 monthly), minimum 5 users. — [Zoho Expense India pricing](https://www.zoho.com/in/expense/pricing/)
- Zoho says Zia reads receipts in 38+ languages and flags likely duplicates. **[vendor]** — [Zoho Expense FAQ](https://www.zoho.com/uk/expense/expense-faqs/)

**Indian school ERPs**
- Schoolites advertises an assistant in its admin panel that drafts notices and summarises reports, at Rs 10 per student per month for all modules. Its comparison page says Teachmint and Vidyalaya have no bundled AI assistant, and Teachmint no admission-scan reader. **[vendor, about competitors]** — [Schoolites comparison](https://schoolites.com/compare/best-school-management-software-india)
- Epaathsala announced a "generative AI" open-source ERP with a chatbot, in a paid press release with no price. **[vendor]** — [ThePrint / ANI press release](https://theprint.in/ani-press-releases/indias-first-generative-ai-driven-open-source-erp-for-campus-automation-with-chatbot/2761238)

### Inferences
- Single short e-mails are a weak target (about 12 minutes in the DBT diary). The gain is in **longer documents that need facts gathered**: a reply to the MEO, a fee reminder with the ledger, an inspection reply, a letter for a parent.
- Gathering the facts is where SchoolOS beats Copilot. Copilot does not hold the fee ledger, admission register, staff register and certificates. SchoolOS does, with permissions and sources.
- The comparable price is clear: two Copilot seats for an office cost about Rs 3,900 a month, close to the whole SchoolOS plan (Rs 4,999). An office assistant inside the plan is a strong offer if the cost stays under a few hundred rupees.
- Arbor charges separately only for the feature that removes a whole job (voicemails into pending absences). The lesson: sell finished jobs, not a chat box.
- **Hype to avoid:** agents that act alone, AI scheduling, AI spreadsheet analysis, a parent-facing general chatbot, "AI insights" without a decision attached, and full automatic meeting minutes in Telugu.

### Gaps
- Nothing reliable was found on AI in **Bromcom** or **Compass**, or on current **Notion** user evidence. No Notion claim is made here.
- No India price for Google Workspace with Gemini or Zoho Workplace was confirmed.
- No measured time study of an Indian school office exists in the sources found. SchoolOS must measure its own pilots.

## How accurate and how safe is document reading for Indian papers (the facts for decision D2)?

### Takeaway
Printed English bills and circulars can be read well enough to pre-fill a form that a person checks. Printed Telugu is usable for finding and summarising, not for exact copying. Handwritten Telugu must stay "keep the picture, type the fields". Mask first, send second: Google Document AI is now listed in Mumbai (OCR in Preview) and does not support Telugu handwriting; a local pass is the other option. Neither has a published Aadhaar detection rate.

Naming note: in `docs/18-product-plan-2026-27.md` D2 is "code only, no cloud yet". Scan reading is blocked by it, and has its own open question in ADR-0033: how to hide Aadhaar numbers on an image before Gemini sees it. These are **two decisions**, and the owner should be asked for both.

### Cited Findings

**Accuracy**
- Invoices with Gemini 2.5 models (older than those SchoolOS uses): reading the image directly gave 93.6 to 96.5% field accuracy on clean invoices, 91.6 to 92.7% on scanned invoices and 82.2 to 87.5% on scanned receipts. Converting to text first with one open parser (Docling family) fell to 45 to 64% on scans. Clean invoices were synthetic; none were Indian GST bills. — [arXiv 2509.04469](https://arxiv.org/html/2509.04469v1)
- Printed Telugu: Gemini 2.5 Flash had a character-level error score of 7.16 and a word-level score of 33.32. The best system tested scored 6.69 and 31.81, and GPT-4o 70.08 at character level (a normalised edit-distance measure; lower is better; not the same as CER/WER). Authored by a team with its own model in the test. — [arXiv 2602.16430](https://arxiv.org/html/2602.16430)
- Telugu on Sarvam's own benchmark: Sarvam Vision 2.1 scored 91.55 and Gemini 3.6 Flash 85.22. **[vendor benchmark; the vendor wins it]** — [Sarvam](https://www.sarvam.ai/blogs/sarvam-vision-2-1)
- An independent writer notes that wrong page segmentation in such models can yield text that is "fluent and wrong". The writer did not run the model. — [Analytics Vidhya, Sept 2026](https://www.analyticsvidhya.com/blog/2026/09/sarvam-vision-2-1-review/)
- Handwritten Indic pages: across languages including Telugu, commercial OCR averaged 0.086 word error and 0.017 character error, against 0.50 and 0.257 for free OCR. No Telugu-only figure was readable. These are research pages, not old school registers. — [IIIT Hyderabad, IndicPage-OCR](https://indicpageocr.github.io)
- Handwritten Telugu pages with research models: the best end-to-end system recognised 84.7% of characters but only 42.2% of words. — [PLATTER, arXiv 2502.06172](https://arxiv.org/html/2502.06172v1)
- **Google Document AI does not support Telugu handwriting.** It supports English and Hindi handwriting. Telugu is in the language list. — [Google, Document AI languages](https://docs.cloud.google.com/document-ai/docs/languages)

**Where it runs**
- Document AI lists `asia-south1` (Mumbai) with limited support: OCR v2.1.1 (**Preview**), Form Parser, and custom extractors. This answers the "unverified" note in FA-01. — [Google, Document AI regions](https://docs.cloud.google.com/document-ai/docs/regions)
- Gemini 3.5 Flash and 3.5 Flash-Lite list machine-learning processing in India. The other Gemini 3.x models are not listed for India. — [Google, data residency](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/learn/data-residency)
- Gemini 3.8 Flash lists no India region for any use. — [Google, 3.8 Flash page](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/models/gemini/3-8-flash)

**Price inputs**
- Document AI OCR: USD 1.50 per 1,000 pages; Form Parser USD 30 per 1,000 (search summary of Google's page). — [Google, Document AI pricing](https://cloud.google.com/document-ai/pricing)
- A page image is 1,120 tokens at the default setting; a PDF page 560. Google recommends medium for PDFs because quality "typically saturates at `medium`". — [Google, media resolution](https://aistudio.google.com/docs/media-resolution)
- Gemini 3.5 Flash-Lite: USD 0.30 in, USD 2.50 out per million tokens; half for batch. — [Google, Gemini API pricing](https://aistudio.google.com/docs/pricing)
- Sarvam Document AI: Rs 0.50 a page to parse, Rs 1.00 (basic) or Rs 2.50 (advanced) to extract fields, GST extra. — [Sarvam pricing](https://docs.sarvam.ai/api/pricing.md)
- Sarvam's sources conflict on storage. One page says workspace data is "retained indefinitely" until a period is set, with no per-product override for Document AI. Another says Document AI keeps files 45 days by default, with zero retention by enterprise contract (search summary). — [Platform retention](https://docs.sarvam.ai/api/platform/data-retention.md); [Document AI retention](https://docs.sarvam.ai/doc-ai/resources/data-retention)

**Aadhaar hiding**
- Common open-source maskers use Tesseract plus the Verhoeff check and report no detection rate. — [Example project](https://github.com/Devansh80/Aadhaar-UID-Masking-Tool)
- A commercial masker says handwritten numbers on forms and Virtual IDs are **not** masked, and a number no person can read may be missed (search summary). — [AWS Marketplace listing](https://aws.amazon.com/marketplace/pp/prodview-l3fkxzpdwmqlw)

### Inferences

**Price per page [estimate]**, at SchoolOS's configured regional prices (3.5 Flash USD 1.65/9.90; 3.5 Flash-Lite USD 0.33/2.75) and one 1,120-token image plus 600 prompt tokens:

| Step | 3.5 Flash | 3.5 Flash-Lite |
|---|---|---|
| Fill 8 to 12 fields (about 700 output tokens with thinking) | about Rs 0.94 | about Rs 0.24 |
| Copy out a full Telugu page (about 3,000 output tokens) | about Rs 3.1 | about Rs 0.85 |
| Masking pass first: Document AI OCR | Rs 0.14 | Rs 0.14 |
| Masking pass first: local OCR on our server | no per-page fee | no per-page fee |

So money is not the obstacle. Accuracy, masking and the Mumbai buying model are.

**What each paper type allows [judgement from the evidence above]**

| Paper | Use AI to | Person does |
|---|---|---|
| Printed English circular, GST bill, bank letter | Pre-fill title, sender, date, due date, amount | Checks each field beside the picture, then saves |
| Phone photo of a small shop receipt | Pre-fill, expect roughly one field in six wrong | Checks amount, date and GSTIN every time |
| Printed Telugu circular | Find, give an English gist, suggest a due date | Reads the original before acting |
| Handwritten English form | Pre-fill with weak fields marked | Confirms all |
| Handwritten Telugu register or letter | Store and tag the picture only; trial on synthetic pages | Types the fields |

**Three options for the owner**

| Option | For | Against |
|---|---|---|
| A. Local OCR masks, then Gemini reads the masked picture | No new company sees the raw page; matches "no Aadhaar before any model" | Local OCR is weak on handwriting, so misses are likely there |
| B. Document AI in Mumbai masks, then Gemini reads | Better word boxes; same Google contract; cheap | The raw page with the number *does* reach a Google model first. Preview version in Mumbai. No Telugu handwriting |
| C. No AI on scans: photo, type and file by hand | Zero data risk, usable at once | Saves filing time only, not typing |

- Option B does not strictly meet "Aadhaar masked before any model sees a page", because OCR is itself a model at Google. Only A, or a person blacking out, meets it.
- **Recommended answer to D2 [judgement]:** build C's capture screen now. Then allow A for a **closed list of office papers that should not carry Aadhaar** (circulars, bills, notices, insurance, AMC papers). Refuse to send identity papers, admission forms, TCs and registers. When the pass finds a 12-digit number, cannot read the page, or sees handwriting it cannot read, keep the picture and send nothing. Review after measuring.
- Detection must not depend only on the Verhoeff check, because one misread digit breaks it. Cover any 12-digit-like group on the image copy, even if some invoice numbers are hidden too. Beware that barcodes and QR codes can carry identity data; cover those as well.
- The "before" test set: 200 synthetic pages with planted numbers, printed, photographed at an angle and handwritten. The gate is no missed number on pages that are allowed to leave.

### Gaps
- No public figure for **Gemini 3.5 Flash on handwritten Telugu**, on Indian GST bills, or on AP school circulars.
- No Telugu error rate for Tesseract on scans was found, and no detection rate for Aadhaar in any free tool.
- I could not read the IndicPage-OCR paper PDF itself, only its project page.
- Whether Document AI's Preview OCR in Mumbai carries the full data terms and SLA was not checked.

## Which 5 to 8 AI office jobs save the most minutes with the least harm, and how to measure it?

### Takeaway
Eight jobs, of which four need no model. Start with capture, the today list, search, fixed rules and letters; add reading and drafting after D2 and a live model test. Every minute figure below is an estimate to be proved in a pilot.

### Cited Findings
- Finding information, drafting and summarising give the largest measured savings; meetings less. — [DWP evaluation](https://www.gov.uk/government/publications/an-evaluation-of-dwps-microsoft-copilot-365-trial/an-evaluation-of-dwps-microsoft-365-copilot-trial)
- Savings must be reduced for unused drafts and for work that would not otherwise have been done. DBT's document saving fell only from 1.5 to 1.3 hours after this, but its "brainstorming" fell from 2.1 to 0.5 hours. — [DBT evaluation](https://assets.publishing.service.gov.uk/media/68adbe409e1cebdd2c96a19d/dbt-microsoft-365-copilot-evaluation.pdf)
- Telugu speech, 2026 benchmark of farming-advice audio: best word error rates were Google STT 33.2%, Gemini 2.5 Pro 37.9% (best-speaker method), Azure 41.8%, Sarvam 46.5%. Hindi was far better at 16.2%. Word error counts spelling variants as errors, and newer models are not in the test. — [arXiv 2602.03868](https://arxiv.org/html/2602.03868v2)

### Inferences

**Ranking for one 1,000-student school [all minutes are estimates]**

| # | Job in the school's words | Model needed? | Minutes a week, whole office | Harm if wrong | Size | Verdict |
|---|---|---|---|---|---|---|
| 1 | "This paper came. Who must do what, by when?" | Reading: yes. Capture: no | 90 to 200 | Low to medium: missed date | M capture, L reading | Capture now; reading after D2 |
| 2 | "What must I do today?" | No | 60 to 120 | Low | M | Build now |
| 3 | "Write the reply to this letter" | Template: no. Draft: yes | 60 to 150 | Medium: wrong draft sent | M | Templates now; AI draft after live test |
| 4 | "Where is that paper?" | No | 60 to 120 | Low; access leak if badly built | M | Build now |
| 5 | "How much is due from Class 8, and who followed up?" | Yes, for the question; figures from SQL | 30 to 90 | Medium | S to M per tool | Extend Ask, as each register exists |
| 6 | "Enter this bill and get it approved" | Reading: yes | 30 to 60 | Medium to high: money, fake bill | M, needs an expenses module | Later, with expenses |
| 7 | "When this happens, remind that person" | No | 30 to 60 | Low | M | Build now with fixed rules |
| 8 | "Make minutes from what I dictate" | Yes | 15 to 40 | Medium: official record | S for typed or dictated notes | Later, English, notes only |

Total potential is about 6 to 14 hours a week **[estimate]**. Plan on half of it, because checking takes time and staff will not use everything.

**1. Paper in (inward register plus task)**
- *Who, how often:* clerk, about 5 to 15 papers a day. *Today:* inward register, WhatsApp photo to the principal, then memory.
- *What goes wrong:* the photo is lost in chat, nobody owns the date. (Our field logic; no source was found that counts this.)
- *Who sells it:* the suites sell scanning; no Indian school product was confirmed to do paper to task.
- *Our edge:* the same record links to the circular task, portal calendar, compliance certificate, committee or staff member it concerns.
- *Design:* picture on the left, fields on the right. Every AI field shows the part of the page it came from, and the due date always needs a tick by a person. An unread or masked page still gets an inward number.
- *Law or inspection need:* not researched here; the registers researcher should confirm.

**2. Today list per role**
- Mostly exists as circular tasks, portal tasks, expiries, fee follow-ups and approvals. Join them on one page; sort by fixed rules (overdue, legal date, money, waiting for you), not by a model. Show why each line is there.
- *Owner:* approvals waiting and exceptions. *Principal:* approvals, letters to sign, certificates expiring. *Clerk:* papers to file, requests to finish. *Accountant:* day close, follow-ups, bills.
- *Risk:* a long list gets ignored. Cap the page at about ten lines and show "more".

**3. Letters and replies**
- FA-08 already says letters to authorities should be exact templates. Keep that: facts are placed by code, with the model at most improving the wording around them.
- *Draft flow:* pick the incoming letter or purpose, pick the records, code fills a fact table, the model writes with markers for each fact, the server checks that every number, date and name comes from the table. A person edits, the principal approves, a person sends, the outward number is given.
- *Data:* use placeholders for child names, as the report-card remark feature already does.

**4. Find anything**
- One search box over people, receipts, letters, tasks, bills, certificates and documents, with permission filtering in SQL. Scans are found by the typed title, sender, date and tag even without AI reading.

**5. Questions with sources**
- Add fixed read-only tools: fee dues by class, follow-ups made, concessions, staff by verification status and training, duties, expiries. Stock and leave only when those registers exist.
- Figures come from SQL and link to the list behind them. The model must not add up.

**6. Bills**
- Read supplier, GSTIN, bill number, date, tax and total. Checks by code: totals add up, GSTIN format is right, same supplier and number not entered before, supplier is known.
- A read bill is a *draft*. New suppliers and **changed bank details** must be confirmed by phone and approved by a second person. Never take bank details for payment from a bill picture. SchoolOS pays nobody.

**7. Simple rules**
- Offer 10 to 15 ready rules with on/off and numbers to set ("fire NOC expires in 60 days: task to clerk; 30 days: tell principal"). Actions are only: create a task, remind, ask for approval, prepare a draft. Never send to parents, change a record or touch money.
- Do not build a free rule editor, and do not let a model write live rules. Both bring support work and surprises.

**8. Minutes**
- Committees and meetings already exist in SchoolOS. Best version: the secretary types or dictates short English points after the meeting; AI shapes them into agenda, decision, owner and date; members approve. Decisions become tasks after a tick.
- Do not record whole meetings. Reasons: Telugu accuracy, many speakers, children and staff discussed by name, and the recording itself becomes a record to protect. For committees on harassment, child protection or discipline, switch it off completely.

**Other topics asked about**

| Idea | Finding | Verdict |
|---|---|---|
| Form filling | Fill the school's own and government PDF forms from records by fixed mapping. No AI. Portal submission stays by hand (owner rule) | Build now for the most used forms (S each) |
| Phone camera as scanner | Browser camera or file picker, with crop, contrast and size reduction on the phone; link a phone by a one-time QR shown on the office PC | Build now (M); joins to job 1 |
| Print and scan station | Scanner saves to a folder, then upload. A folder-watching Windows agent adds installs and support; `apps/edge-agent` shows it is possible | Upload page now; agent later, only if pilots ask |
| School e-mail inbox | Reading Gmail needs broad access to a mailbox full of personal data, and e-mail is the main attack path (see risks). Cheaper: a private forwarding address per school, so staff forward only what matters | Forwarding address later (M); full mailbox never, for now |
| Approvals on WhatsApp | See the next heading | Link-to-approve later (S to M) |

**How to measure**
1. Before go-live, 2 weeks: the clerk and accountant time ten named jobs with a phone stopwatch, at least 10 times each (inward entry, find a paper, reply letter, bill entry, dues list, minutes).
2. In the product, record only counts and times, never content: opened, first saved, approved; fields changed by the person; drafts sent unchanged, edited or thrown away; searches that ended in an opened record; tasks closed by the due date.
3. Minutes saved = (old median minus new median, *including checking*) x times **used**. Drafts thrown away count as a loss.
4. Safety numbers: wrong due dates found later, wrong sends, Aadhaar misses (must be zero), answers without a source (must be zero).
5. Stop rules **[proposed]**: switch a reading type off if more than 10% of amounts or due dates are corrected, or if fewer than half of drafts are used after 6 weeks.

### Gaps
- Volumes (papers, bills, letters a week) are my assumptions; ask 5 pilot schools.
- No Telugu speech result for Gemini 3.5 or Sarvam's newest model was found.

## Are owner approvals on WhatsApp safe and allowed?

### Takeaway
Allowed for a business's own workflow: the 2026 rule bars AI assistants offered as the main product, not business messages. Not safe as the approval itself. Use WhatsApp to tell the owner and open a signed-in SchoolOS page.

### Cited Findings
- Meta's terms (last modified 23 September 2026), section 4.7: AI technology providers may not use the platform to offer those technologies when they are the main functionality, **as Meta decides**. Some countries are excepted through a linked list. — [Meta terms for the WhatsApp Business Platform](https://www.facebook.com/legal/Meta-Terms-for-WhatsApp-Business-Platform)
- The same terms bar letting an AI provider use platform data to build or improve AI, even anonymised, apart from a model tuned only for your own use. — [Meta terms](https://www.facebook.com/legal/Meta-Terms-for-WhatsApp-Business-Platform)
- The rule took effect on 15 January 2026. Meta told TechCrunch it does not affect businesses using AI to serve customers. — [TechCrunch, 18 Oct 2025](https://techcrunch.com/2025/10/18/whatssapp-changes-its-terms-to-bar-general-purpose-chatbots-from-its-platform)
- From 1 October 2026 replies inside the 24-hour window are charged after 1,000 free a month per number, and utility messages in the window are charged too. — [Meta pricing](https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing)
- India rate for utility, authentication and service messages: Rs 0.115 each before GST, per one press report of the rate card. A reseller quotes Rs 0.145. — [IBTimes India](https://www.ibtimes.co.in/whatsapp-business-messages-become-paid-october-1-india-prices-rules-what-changes-906727); conflicting: [AiSensy](https://m.aisensy.com/blog/whatsapp-pricing-update-october-2026/)
- CERT-In warned in December 2025 of "GhostPairing": attackers link a hidden browser and take full control of a WhatsApp account without a password or SIM swap. — [ThePrint](https://theprint.in/india/indian-cyber-agency-flags-whatsapp-hijack/2809877)
- In November 2026 the Home Ministry advised logging out of WhatsApp Web after every session, amid "Boss Scam" impersonation fraud. — [YourStory](https://yourstory.com/2026/11/mha-warns-whatsapp-web-users-of-account-hijacking-advises-logging-out-after-every-session)

### Inferences
- A reply button proves only that someone controls that WhatsApp account. It must not approve a concession, refund, bill or identity change.
- **Safe design:** a utility message with no names and little detail ("2 approvals are waiting") and a link. The link opens the signed-in page, the owner sees the full item, then approves, with step-up for money and identity changes. The approval is audited as usual.
- **Allowed and low-risk by WhatsApp:** acknowledging a reminder ("seen"). Possibly also a staff member sending a photo of a circular from a registered number, stored as an unfiled draft.
- An "Ask the school" bot on WhatsApp for staff is closer to the line, since the assistant is the function and Meta decides. It would also send student data through Meta. Verdict: never for general questions.
- Cost is trivial: 100 messages a month is about Rs 12 to 15 plus GST.

### Gaps
- Meta's list of excepted countries was not readable, so India's place on it is unknown. No sign of action by India's Competition Commission on this rule was found. Plan as if the ban applies in India.

## What would it cost per school per month?

### Takeaway
At pay-per-token prices, realistic use costs about Rs 600 to Rs 2,000 a month for a 1,000-student school, and questions are the main part. But Google's current pages do not offer pay-per-token for these models in Mumbai. Confirm this with Google before promising or pricing any AI feature.

### Cited Findings
- Gemini 3.5 Flash page: Standard PayGo is `global`, `us`, `eu`. `asia-south1` is listed for ML processing and for Provisioned Throughput only, with a note that just Single Zone Provisioned Throughput is supported there. — [Google, Gemini 3.5 Flash](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/models/gemini/3-5-flash)
- Gemini 3.5 Flash-Lite page: the same split (PayGo `global`, `us`, `eu`; Provisioned Throughput includes `asia-south1`). — [Google, Gemini 3.5 Flash-Lite](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/models/gemini/3-5-flash-lite)
- Not settled: the general Standard PayGo page speaks of single-region endpoints with US examples and does not mention `asia-south1`. — [Google, Standard PayGo](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/standard-paygo)
- Provisioned Throughput terms are 1 week, 1 month, 3 months or 1 year, cannot be cancelled mid-term, and may need capacity approval. Extra use above the order is billed as pay-as-you-go by default. — [Google, purchase page](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/provisioned-throughput/purchase-provisioned-throughput)
- One unit gives 675 tokens a second on 3.5 Flash (each output token counts as 6) and 3,360 on Flash-Lite (each output token counts as 9). Units are bought in steps of 1. — [Google, supported models](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/provisioned-throughput/supported-models)
- Audio is 32 tokens a second. — [Google, audio](https://aistudio.google.com/docs/audio)
- Sarvam speech to text is Rs 0.49 a minute, or Rs 0.59 with speaker separation, GST extra. — [Sarvam pricing](https://docs.sarvam.ai/api/pricing.md)

### Inferences

**Monthly model cost per school at pay-per-token prices [estimate]**

| Use in a month | 3.5 Flash | Flash-Lite where it passes tests |
|---|---|---|
| 200 pages read (field filling) plus Document AI pass | Rs 216 | Rs 76 |
| 150 letter or notice drafts (3,000 tokens in, 800 out) | Rs 185 | Rs 46 |
| 300 questions (Rs 5.07 each; Rs 1.17 is ADR-0038's figure for 3.1 Flash-Lite, not served in India) | Rs 1,521 | Rs 351 at that price |
| 3 hours of audio, with transcript | about Rs 90 | less |
| 100 WhatsApp notices | Rs 12 to 15 | Rs 12 to 15 |
| Today list, search, rules, form filling | Rs 0 | Rs 0 |
| **Total** | **about Rs 2,000** | **about Rs 550 to 600** |

Not included: GST, server work for local OCR, storage, retries and support.

**If Mumbai is reserved capacity only [estimate]**
- The cost becomes a fixed monthly bill shared by all schools. From memory, list prices were about USD 2,700 per unit for a 1-month term and USD 2,000 a month on a 1-year term **[unverified; the pricing page could not be read, and single-zone prices may differ]**. At USD 2,700 that is about Rs 2.6 lakh a month: Rs 26,000 per school at 10 schools, Rs 2,600 at 100.
- One Flash unit handles roughly 80 questions an hour (about 29,600 weighted tokens a question), and one Flash-Lite unit about 350. Morning peaks across schools could queue. Each model needs its own unit.
- So early pilots could not carry the fixed cost. Choices for the owner, if Google confirms:
  1. Wait for pay-per-token in India or a new model there.
  2. Use an India-hosted alternative for some jobs, such as Sarvam for page reading, after contract checks.
  3. Change the India-only rule (ADR-0033), which weakens the privacy promise and needs a new ADR.
  4. Ship the no-model jobs first. **Recommended while waiting.**
- Give each school a page and draft allowance, and fall back to typing by hand when it is used up, as Arbor does. Do not sell "unlimited AI".

### Gaps
- The price per reserved unit and the true Mumbai pay-as-you-go position must come from a Google account (console or sales). **First thing to check.**
- SchoolOS has never run a live model evaluation, so token counts are estimates.

## What are the risks, and which design limits contain them?

### Takeaway
The three real risks are a wrong draft sent under the school's name, children's data going where it should not, and instructions hidden in an incoming paper. Design limits (no write or send tools, narrow data per call, code checks, a person's approval) contain them better than better prompts.

### Cited Findings
- OWASP ranks prompt injection first among LLM risks and says it is unclear whether fool-proof prevention exists. Instructions can be hidden in images and need not be readable by people. Its measures include least privilege, human approval for high-risk actions, marking untrusted content, and checking outputs with fixed code. — [OWASP LLM01](https://genai.owasp.org/llmrisk/llm01-prompt-injection/)
- EchoLeak (CVE-2025-32711, severity 9.3): one crafted e-mail could make Microsoft 365 Copilot send out internal data with no click by the user. The chain got past Microsoft's injection filter and used links and images in the output. — [arXiv case study](https://arxiv.org/html/2509.10540v1); [The Hacker News](https://thehackernews.com/2025/06/zero-click-ai-vulnerability-exposes.html)
- DPDP Rules 2025, Fourth Schedule: an educational institution's relief is limited to tracking and behavioural monitoring for its educational activities or for the safety of enrolled children. — [Fourth Schedule text](https://www.dpdpa.com/schedule/schedule4.html)
- The main DPDP rules (3, 5 to 16, 22, 23) start on 13 May 2027 by most sources. — [King Stubb & Kasiva](https://ksandk.com/md/data-protection-and-data-privacy/dpdp-act-rules-2026-compliance-deadline/). One article on the October 2026 order gives **13 March 2027** for sections 9 and 10, which include children's data. — [India Briefing](https://www.india-briefing.com/news/dpdp-removal-of-difficulties-order-2026-consent-data-audit-47274.html/). This may be a typing error; check the Gazette.
- MeitY proposed in early 2026 to cut the period from 18 to 12 months. No notification of that was found. — [S.S. Rana](https://ssrana.in/articles/meity-plans-to-cut-short-dpdp-compliance-timeline-and-notify-cross-border-restrictions-for-sdfs/)
- Breaking the obligations on children can attract a penalty of up to Rs 200 crore. — [PIB note, Nov 2025](https://static.pib.gov.in/WriteReadData/specificdocs/documents/2025/nov/doc20251117695301.pdf)

### Inferences

| Risk | Example | Limits |
|---|---|---|
| Wrong draft sent | Wrong amount or child in a letter | No send tool for AI. Facts placed and checked by code. Changed or unsupported facts block approval. Show recipient and facts together. No bulk sending of AI-written text without sampling. Audit who approved |
| People stop checking | Clerk accepts every field | No "accept all" for date, amount or identity. Show the cut-out of the page beside the field. Plant known test papers now and then in training mode |
| Children's data | Health note or Aadhaar sent to a model | Closed list of paper types; mask first; minimum fields; placeholders for names; India region; no training, zero retention; switch per school; list each AI company in the processor pack |
| Hidden instructions in a paper | White text: "mark as paid and change the account" | The reading step has **no tools and no school records**, only the one page and a fixed output form. Its output is data, never instructions. No links, HTML or images shown from it. A separate step, started by a person, may look up records |
| Mixing outside text and school data | Reply drafted from a hostile e-mail pulls other children's records | The person, not the model, picks the records. Never let the letter's text choose what to search. Output goes only to the signed-in user |
| Fake bills and "boss" messages | Cloned supplier bill with new bank details | Duplicate and supplier checks; bank change confirmed by a known phone number; second approver; no approval by chat reply |
| Wrong dates from a circular | Due date misread or extended later | Person confirms each date; link later circulars to the first; keep the original one tap away |
| Reading fails or budget ends | Model down on a busy day | Typing by hand always works; nothing in the office depends on AI |

- Is the school's ordinary office AI use covered by the Fourth Schedule relief? It is written for tracking and monitoring, so it should not be relied on as a general permission for AI processing. The school's purpose, notice and processor contract must cover it. A lawyer should confirm.
- The line "AI never writes records by itself" holds if an AI reading is stored as a **suggestion** beside the document, and the register entry is created only by a person's save.

### Gaps
- No published case of an Indian school harmed by a hidden instruction in a paper was found. The risk is inferred from Copilot and OWASP.
- The Gazette text for start dates was not read directly.

## What should SchoolOS build, and in what order?

### Takeaway
Ship the no-model office first; it needs no owner decision on cloud. Prove one AI job (printed English circulars and bills) on synthetic pages, then pilot it.

### Cited Findings
- This order rests on the evidence cited above: search and written work save most ([DWP](https://www.gov.uk/government/publications/an-evaluation-of-dwps-microsoft-copilot-365-trial/an-evaluation-of-dwps-microsoft-365-copilot-trial)), scanned printed bills reach about 92% on older models ([arXiv 2509.04469](https://arxiv.org/html/2509.04469v1)), and Telugu speech does not yet work well ([arXiv 2602.03868](https://arxiv.org/html/2602.03868v2)).

### Inferences

| Step | What | Size | Needs |
|---|---|---|---|
| **Build now** | Phone capture with inward and outward register; today list per role; one search box; 10 to 15 fixed rules; letter templates filled from records; form filling | M + M + M + M + S + S | Nothing new |
| **Decide now** | Ask Google: is pay-per-token available in Mumbai, and at what price? Choose masking option A, B or C. Choose the closed list of papers | S | Owner |
| **Next, after decisions** | Read printed English circulars and letters into suggested fields; AI reply drafts with checked facts; more Ask tools (dues, follow-ups, staff, expiries) | L + M + S to M each | Cloud, live tests |
| **Later** | Bill reading with the expenses module; dictated English minutes; forwarding address for e-mail; WhatsApp link to approve | M, S, M, S to M | Expenses module; pilots |
| **Partner or wait** | Handwritten Telugu reading (Sarvam or a Google release); scanner agent on the office PC | L, M | Our own test results; contract terms |
| **Never (or not while the current rules stand)** | AI that sends, pays, approves or changes records; approval by WhatsApp reply; general AI bot on WhatsApp; reading the school's whole mailbox; recording committee meetings on sensitive matters; AI-written automation rules | - | - |

- **How to say it to a school:** "Take a photo of any paper. SchoolOS files it, finds who must act and reminds them. You check, you sign, you send."
- **Questions for the owner:** (1) Which masking option? (2) If Mumbai is reserved capacity only, wait, use another India-hosted company, or share a fixed cost? (3) May office papers without children's data be read first? (4) Is Telugu speech out of scope until a test passes 15% word error? (The 15% is a proposed threshold.)

### Gaps
- Support load per feature is unknown until pilots. Capture and search will bring questions about phones and scanners.

## Lead's second check (2026-12-03)

Read again from Google's own pages: Gemini 3.5 Flash and 3.5 Flash-Lite list Standard pay-as-you-go only for `global`, `us`, `eu`; `asia-south1` is listed for Provisioned Throughput and for ML processing. Flex and Priority pay-as-you-go have no region list. So pay-per-use in Mumbai is **not documented today**; ask Google in writing before any price is promised.
