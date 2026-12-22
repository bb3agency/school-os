# Presenting SchoolOS: know it by heart

| Field | Value |
|---|---|
| Version | 0.2 · 2026-12-04 (walked on the running demo school, FR-QA5-083) |
| Audience | The person who presents SchoolOS to a school owner (correspondent) and principal |
| Use with | [Demo school and demo script](demo-school.md): how to start the demo, who signs in, every screen; [Guided walk](../pilot/07-guided-walk.md): 20 and 7 minutes, step by step. This page is what to say, what to understand and what they will ask |
| Data | Synthetic only. Say at the start: "Everything you see is made-up sample data" |

Learn it in this order: the story (section 1), then the walk (section 2) with the demo open, then
the short explanation (section 3), then one script (section 4), then the hard questions (section 5).

## 1. The story

**In one sentence.** The office enters each student once; SchoolOS checks the record against the
admission register, Aadhaar as printed, UDISE+ and the board list, and shows what differs while
there is still time to fix it.

**The problem, as a school lives it.** A Class X child is "K. Sai Venkata" in the admission register,
"Kondapalli Sai Venkata" on Aadhaar, and spelled a third way in UDISE+. Nobody sees it until the
board portal refuses it, or the certificate is printed wrong. Then the parent, the office and the
principal lose days. The same details are typed again for every portal, every certificate and every
list.

**What changes.**

1. **Enter once.** The school starts from the Excel sheet it has. An import can be undone for 24 hours.
2. **Check early.** Every difference is listed, with who has to act: the school, the parent or the MEO.
3. **Fix with evidence.** One person asks for the change and attaches the paper. Another approves. SchoolOS never changes an official record by itself.
4. **Use everywhere.** Certificates, registers, portal sheets, hall tickets, report cards, receipts and notices come from the same checked record.
5. **Ask.** "When are the half-yearly exams?" gets an answer with its source, or "not found in school records".

**Why a school owner cares.** Fewer mistakes with the school's name on them; every receipt, refund
and concession traceable to a person; one page every Monday without asking anyone for a report.

**What it is not.** Not accounting (Tally stays), not a parent app, not a portal robot. The paper
admission register stays the legal record.

## 2. Walk it yourself, role by role

Do this alone, twice, before you show anybody. Start the demo as in
[demo-school, section 1](demo-school.md#1-make-the-demo-school-laptop-only). At each stop, do the
action, then say the last column aloud in your own words.

The menu on the left starts with **Every day**: the pages that role opens all day. The others stand
under their group (**Records**, **Checks and submissions**, **Fees**, ...): select the group's name to
open it, or press **Ctrl K** and type a word. Where the table names a group, the page is in there.

| # | Sign in as | Go to and do | The point to remember |
|---|---|---|---|
| 1 | `office.demo` | **Home.** Read what waits today | The day starts with the work, not with a menu |
| 2 | | **Students.** Search a father's name, then the last digits of an admission number | A parent is standing at the counter. You find the child by whatever they tell you |
| 3 | | Open the student. **Details** shows the value used and, beside it, what the other records say; **By source** shows every source in its own column | This is the heart of SchoolOS: one child, four sources |
| 4 | | Checks and submissions → **Check before submitting**, then **Board readiness** | Not "you have errors" but "these children are not ready, and this is who must act" |
| 5 | | On **Board readiness**, under **Sections**, select **Open section** for Class X · A. Below the table: **Print slips for this section** | The parent leaves with a paper that says exactly what to correct |
| 6 | | **Correction requests** → **Request a correction**, with a file as evidence | The clerk can ask. The clerk can't approve |
| 7 | `principal.demo` | **Correction requests**: approve it, with "Confirm it's you" | Two people, one paper, recorded for good |
| 8 | | **Ask the school.** "When are the half-yearly exams?", then "What is the bus fare to Guntur?", which is in no document | It shows its source. It says "not found" instead of guessing |
| 9 | `teacher6a.demo`, on your phone or in a narrow window | **Attendance.** Mark two children absent and save | Everyone starts as present. A teacher sees only their own section |
| 10 | `accounts.demo` | **Collect fees.** Take a part payment, look at the receipt, then **Daily collection**: close the day | Receipt numbers never skip. The close asks for the notes counted |
| 11 | | Ask to cancel that receipt | It isn't deleted. It needs a second person and keeps its number |
| 12 | `exams.demo` | **Entry progress**, then **Exam schedule**: the half-yearly exam and its seating plan | Who hasn't entered marks, before the last evening |
| 13 | `office.demo` | **Certificates**, then the button **TC requests** | A TC comes from the checked record, and a second person approves it |
| 14 | `owner.demo` | School admin → **Compliance certificates**, then **Weekly brief** | The fire NOC that ends in three weeks; one page of counts, never a child's name |
| 15 | `operator.owner@example.invalid` at `/platform/sign-in` | **Schools**, **Plans and pricing**, **Invoices**. The demo school is on the list, on the ₹4,999 plan | This is our side. There is no student to open here |

Ready when you can answer without looking: who can approve a correction, what happens to a cancelled
receipt, what a teacher can't see, and what our own staff can't see.

## 3. How it works, in plain words

**Where the data is.** In India: in Amazon's data centre in Mumbai, with encrypted backups in
Hyderabad. The school needs only a browser.

**How schools are kept apart.** Every row in the database carries the school it belongs to, and the
database itself refuses to show it to anybody else. It doesn't depend on a programmer remembering it.

**Who sees what.** A role decides what you may do; a scope decides for which children. Owners,
principals and office admins sign in with a second step, an app on their phone.

**What happens to a change.** Every important action is written to a log that can't be edited. Each
line is tied to the one before it, so a removed or altered line shows when the log is checked.

**How the AI works.** It is like a clerk who may read only the files *you* may open, must put a finger
on the line the answer came from, and has no pen. First SchoolOS finds the passages you are allowed
to see; only those go to the AI; each source is checked before the answer is shown.

**Aadhaar.** Only the last four digits and the details as printed. A full number found in an upload
is masked.

**Our own staff.** They can't open a school's records on their own. They ask, the owner or principal
approves, it is read only, it ends by itself and the school sees what was opened. The one exception
is a legal duty or an active security incident: two of our people must confirm it, and the school is
told at once.

## 4. Scripts

### 4.1 Ten minutes, to an owner and a principal

Screens open beforehand: the office's **Board readiness** in one browser, the principal in another,
the owner's **Weekly brief** in a third. Two people in the same browser sign each other out: use
another browser, or a private window.

| Minute | Show | Say |
|---|---|---|
| 0 | Nothing. Look at them | "Last year, how many of your Class X children had a name or date of birth that didn't match at registration? Who found it, and when?" Then be quiet and let them tell you |
| 1 | Students, one child, four sources | "This is made-up data. One child: what your register says, what Aadhaar says, what UDISE+ says, what the board has. Here the spelling differs" |
| 2 | Board readiness | "These children are ready. These aren't. For each one it says who must act: you, the parent or the MEO" |
| 3 | The parent letter | "The parent gets this today, not in the last week" |
| 4 | The correction, then the principal's approval | "Your clerk asks and attaches the certificate. You approve. Nobody can approve their own request, and SchoolOS never changes a record by itself" |
| 6 | Ask, with a source; then one not found | "It answers from your papers and shows which one. And when it isn't there, it says so" |
| 7 | Receipt, then the day close | "Receipt numbers never skip. A cancelled receipt stays, with the name of who asked and who approved" |
| 8 | Compliance, then the brief | "Your fire NOC ends in three weeks. And this is your Monday page: counts, no names" |
| 9 | The pricing page | "The prices are on our website. Then the next step: ..." and stop talking |

**The next step to ask for** is small: forty minutes with the person who does board registration, to
walk their real year on sample data. Not a signature.

### 4.2 Thirty minutes

Use the [tour by role](demo-school.md#3-the-30-minute-full-tour-by-role). Choose three roles, not
seven: the office always, then the two people in the room. Keep the last five minutes for questions.

### 4.3 If something breaks

Say "this is running on my laptop, let me show you the next part" and go on. Don't repair it in
front of them. Pictures of the main screens on the desktop are your spare wheel.

## 5. Hard questions, honest answers

| They ask | Answer |
|---|---|
| We already have an ERP. Why this? | "Keep it. Does it tell you which Class X children will be refused by the portal, and why? That is what we do first. SchoolOS works beside your ERP, and the fee part can stay off" |
| Which schools use it? | Today, the truth: "You would be among the first. So you get our full attention, and you can take all your data and leave whenever you want." Never invent a school |
| Does it fill in UDISE+ or the board portal? | "No. The portals give no such way. It checks your data and prepares sheets in their order; your staff submit as today" |
| What if the internet goes? | "You need the internet to work in it. If the line drops while a teacher marks attendance, the marks stay on that device until they can be saved. Your paper registers stay" |
| Is our data safe? | Use section 3: kept apart in the database, in India, second step for those with power, our staff need your approval. Then: "An outside security test is planned before the first school goes live", only while that is true |
| Can your staff see our children? | "Not without your approval, except for a legal duty or a security emergency, and then you are told at once" |
| Will the AI make things up? | "It must show the line it used, and an answer without support isn't shown. Read the source, as you would with a new clerk. It can't change anything" |
| Is our data used to train AI? | "No" |
| What about the new privacy law (DPDP)? | "You decide why the data is used; we work on your instructions, under an agreement. SchoolOS has the notices, the requests register and the consent records. It doesn't replace your lawyer" |
| What if you close down, or we leave? | "The owner can download everything at any time: records, documents and the log. If you leave, we delete your records within 30 days and give you a certificate of deletion" (the log and the last backups stay for up to a year) |
| Where do the fees go? | "To your own bank account. We never hold your money" |
| Can parents log in? | "No. They get a message from your school's own WhatsApp number, if they agreed, with a page to read. Fewer passwords, fewer calls" |
| Telugu? | "Staff screens are in English today. Much of the Telugu work exists and is switched off until a fluent reader has checked every line" |
| My clerk isn't good with computers | "Let them try. Ask them to find a child by the father's name." Give them the mouse |
| How long does it take to start? | "We begin with your Excel sheet, check it with your office, and go live when the go-live checklist is done. I'll give you a date after I've seen how you keep your lists today." Don't promise days |
| It's expensive | "One wrong board registration: how many days did it cost, and whose?" Then the price, plainly. Don't discount in the room |
| Can you also do buses, timetable, payroll? | "No, not today." Write down who asked and why |

## 6. Numbers to know

| What | Number |
|---|---|
| Shared plan | ₹4,999 a month, and ₹15,000 once |
| Dedicated plan | ₹9,900 a month, and ₹49,000 once |
| AI answers (optional) | 300 a month for ₹699; 1,000 for ₹1,499; 3,000 for ₹3,499; each extra answer ₹1.50 |
| GST | Added to every price |
| Undo an import | 24 hours |
| Our support access | At most 8 hours, read only |

The prices are those of the public pricing page. If the two ever differ, the page is right.

## 7. Don't say

- "AI-powered". Say what it does: "it answers from your papers and shows which one".
- "100 % secure", "government approved", "certified". None of these is true.
- "Automatic correction". It is the opposite of what SchoolOS does.
- That a format is official when the screen says it isn't yet confirmed.
- That the laptop demo shows the real AI. The wording there comes from an offline stand-in.
- That AI answers are ready for a paying school, until Google has confirmed in writing how its model can be bought in Mumbai.

## 8. Before the day

- [ ] `make demo-reset` on the same morning (today's registers are part of it), then sign in once as each role you will show
- [ ] Laptop charged, screen at 1366×768 or larger, notifications off, phone silent
- [ ] Your own hotspot, although the demo needs no internet
- [ ] A printed parent letter, a TC and a receipt from the demo: people believe paper
- [ ] Their board, number of students and last board registration, found out beforehand
- [ ] One sentence for the next step you will ask for
- [ ] After it: write down the exact words they used for their problem, the same day

**Practise** with somebody playing the principal who interrupts at minute two with "we already have
software". If you get back to the child with two spellings within a minute, you are ready.
