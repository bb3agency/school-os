# 07 · Guided walk of the demo school

| Field | Value |
|---|---|
| Version | 0.1 · 2026-12-22 (wave V1, FR-SHW-020..030) |
| For | The person who shows SchoolOS to a school's owner or principal. You do not need to be a school clerk |
| Use with | [Presenting SchoolOS](../guides/presenting-schoolos.md) (the story, what not to say) and [Demo school](../guides/demo-school.md) (starting the laptop, every problem and its fix) |
| Data | Made-up sample data only. Never type, upload or photograph a real child's details |
| Kept true by | `apps/api/tests/devtools/test_guided_walk.py`: it fails when a menu name, address, person, button or price on this page no longer exists |

Two walks: **20 minutes** for a first meeting, **7 minutes** when they have only a moment. Both tell
one story: a child's details do not match, you see it early, you fix it with a paper and two
people, and the same checked record then does the rest of the office's work.

## 1. Before you go in

1. **On the same morning**, not the evening before: start the laptop's SchoolOS with
   `make dev-host` and leave that window open. In a second window run `make demo-reset`. It takes a
   few minutes and makes a fresh demo school as of today. Today's registers are part of it, so
   yesterday's copy says "not marked" for every class.
2. Keep `make dev-host` running two more minutes, so Ask the school can read the documents.
3. The window of `make dev-host` prints the address, the sign-in names and the password. They are
   not written here on purpose.
4. Open one browser window for each person of the walk and sign in. Two people in one browser sign
   each other out, so use other browsers, browser profiles or private windows.
5. Do the walk once yourself. Then run `make demo-reset` again and sign in again, because the
   correction you approve can be approved only once.
6. Save pictures of the main screens on the desktop.

**What a fresh copy holds.** 400 children from Nursery to Class XII, with about 15 blocking problems
planted in their records. Four classes have not marked attendance today (VI-A is one of them). One
correction waits for the principal and one was approved. The school's fire certificate ends in
three weeks and its water certificate has expired. One office task is late. Fees are set up for
Class X only: say so if they ask about another class.

**It follows the calendar.** The dates move with the day you run it. On a Sunday or a school
holiday no register can be marked: show the last working day, which is marked. In June and July
the half-yearly exam and its circular do not exist yet, and there are no report cards.

## 2. The 20-minute walk

Start by saying: "Everything you see is made-up sample data."

| Minutes | Step | Sign in as | Menu | Address |
|---|---|---|---|---|
| 0-2 | 1 | `principal.demo` | Home | `/` |
| 2-5 | 2 | `office.demo` | Board readiness | `/findings/readiness` |
| 5-7 | 3 | `office.demo` | Check before submitting | `/findings` |
| 7-9 | 4 | `principal.demo` | Correction requests | `/change-requests` |
| 9-11 | 5 | `office.demo` | Students | `/students` |
| 11-13 | 6 | `teacher6a.demo` | Attendance | `/attendance` |
| 13-15 | 7 | `accounts.demo` | Collect fees | `/fees/collect` |
| 15-17 | 8 | `principal.demo` | Ask the school | `/ask` |
| 17-18 | 9 | `owner.demo` | Compliance certificates | `/compliance` |
| 18-20 | 10 | `owner.demo` | Weekly brief | `/brief` |

A page you do not see at once stands under a group of the menu: select the group's name, or press
Ctrl K and type a word of the page's name.

### Step 1. The principal's morning

- **Do:** Stay on Home. Point at **The school today**, then at **Blocking problems**.
- **Say:** "This is what you see first in the morning: which classes have not marked attendance, what is late, what waits for you, and how many children have a problem that a portal would refuse."
- **Solves:** you do not have to go round asking what is pending.

### Step 2. Which Class X children are not ready

- **Do:** Choose the tab for AP SSC. Under **Sections**, choose **Open section** for Class X · A. On a child who is not ready, choose **Open**, then **Print parent slip**.
- **Say:** "These children are ready for board registration and these are not. For each one it says who must act: the school or the parent. The parent gets this paper today, not in the last week."
- **Solves:** mismatches found on the last day of registration.
- **Be honest:** the screen says **Format not yet confirmed**. The check follows public guidance; no board has confirmed it.

### Step 3. One problem, looked at closely

- **Do:** Open the first problem of the list. Show **What was found**, then **How to fix it**. Point at **Request a correction**, but do not send one now.
- **Say:** "The admission register says one thing and another record says something else. SchoolOS shows it and suggests what to do. It never changes a record by itself."
- **Solves:** typing the same child differently in every place.

### Step 4. The principal decides

- **Do:** Choose the tab **Waiting for me** and open the request. Choose **Show the evidence**, then **Approve**, and **Approve** again in the box. If it asks **Confirm it's you**, type the password again.
- **Say:** "The clerk asked and attached the paper. You decide. Nobody can approve their own request, and the old value stays in the history."
- **Solves:** changes to a date of birth that nobody can explain a year later.

### Step 5. A certificate at the counter

- **Do:** Type a father's name or a class in the search box and open a child. Choose **Go to**, then **Issue a certificate**, then **Bonafide certificate**. Choose a **Purpose** and then **Issue certificate**.
- **Say:** "A parent is standing at the counter. The details come from the checked record and the serial number comes by itself."
- **Solves:** certificates typed by hand, with a spelling mistake or a number used twice.
- **If it says "Not yet verified":** the sample records have not been ticked off against a paper register. Say "until your clerk has checked a record against the register, it reminds you".
- **If it says "Fix these first":** that child has a blocking problem. Say "it will not print a certificate from a record that does not match", then take another child.

### Step 6. The teacher's two minutes

- **Do:** Make the window narrow, like a phone. The class is VI-A and the date is today. On one child choose **Absent** (the letter A) and choose **Save attendance**.
- **Say:** "Everyone starts as present, so the teacher marks only who is not there. She sees her own class and no other."
- **Solves:** registers that are filled in at the end of the week.

### Step 7. A fee, and a receipt that cannot vanish

- **Do:** In **Student name or admission number** type `SYN-003` and choose a child. If nothing is due for that child, choose another. Type 100 in **Amount (₹)** and choose **Save and print**. Close the print window and choose **Open the receipt**.
- **Say:** "Receipt numbers never skip. A wrong receipt is not deleted: the clerk asks, a second person approves, and it keeps its number. The money goes to your account, never through us."
- **Solves:** cash that cannot be matched to a receipt.

### Step 8. Ask the school

- **Do:** Type "When does our fire NOC expire?" and choose **Ask**. Then type "When does the swimming pool open?", which is in no record.
- **Say:** "It answers from your own records and shows where the answer came from. When it is not there, it says so instead of guessing."
- **Solves:** hunting through files for one line.
- **Be honest:** "On this laptop the wording comes from a simple stand-in, not the real AI." See section 5.

### Step 9. The school's own papers

- **Do:** Point at the certificate marked **Expires soon** and the one marked **Expired**.
- **Say:** "Your fire certificate ends in three weeks. You hear it from this page, not from an inspector."
- **Solves:** renewals that are remembered too late.

### Step 10. The owner's Monday page

- **Do:** Scroll the brief once, from **Readiness by board and portal** to **More about fees**.
- **Say:** "This is your week on one page. Counts only, no child's name." Then the next step: "May I sit for forty minutes with the person who does your board registration?" Then stop talking.
- **Solves:** asking three people for a report.

## 3. The 7-minute walk

Sign in the three people before you start. The steps are those of section 2.

| Minutes | Step | Sign in as | Menu | Address |
|---|---|---|---|---|
| 0-2 | 2 | `office.demo` | Board readiness | `/findings/readiness` |
| 2-4 | 4 | `principal.demo` | Correction requests | `/change-requests` |
| 4-5 | 8 | `principal.demo` | Ask the school | `/ask` |
| 5-6 | 9 | `owner.demo` | Compliance certificates | `/compliance` |
| 6-7 | 10 | `owner.demo` | Weekly brief | `/brief` |

If they are interested in money, replace steps 8 and 9 with step 7 (`accounts.demo`).

## 4. If something goes wrong in the room

Say "this is running on my laptop, let me show you the next part" and go on. Do not repair it in
front of them.

| You see | Do this |
|---|---|
| A page does not load | Reload once. If it stays, use your pictures and go to the next step |
| You are signed out | Sign in again. Somebody else signed in in the same browser |
| No correction waits in step 4 | It was approved in your practice. Open the approved one and show its **Timeline** |
| Attendance says **Not a school day** | It is a Sunday or a holiday. Choose the last working day |
| Ask finds nothing, or shows only passages | The documents are not read yet, or Ask is off. Skip the step. Afterwards see [Demo school](../guides/demo-school.md#if-something-goes-wrong) |
| The print window or a PDF does not come | Show the page on the screen and go on |
| Nothing works | Tell the story with your pictures, and offer to come back |

Afterwards, run `make demo-reset` before the next demo.

## 5. What needs setting up outside SchoolOS

| Part | What the demo shows | What a real school needs first |
|---|---|---|
| AI answers in Ask the school | A stand-in that runs on the laptop. It repeats the best matching sentences with their source. It is not a real AI model | The Google AI service set up for SchoolOS in Mumbai. Until it is confirmed, do not promise a date |
| WhatsApp messages to parents | Not connected. No message is sent, so do not show or promise a live one | The school's own WhatsApp number, connected through Meta, templates approved by Meta, and parents who agreed |
| Online fee payment | Not connected. The demo takes fees at the counter | The school's own Razorpay account |
| Tally | Not connected | The connector on the school's Tally computer, switched on for that school. It only reads |
| E-mail | Nothing leaves the laptop | Set up by us for the live service |

## 6. Questions a principal will ask

| # | Question | Short, honest answer |
|---|---|---|
| 1 | What does it cost? | "₹4,999 a month and ₹15,000 once on the Shared plan. ₹9,900 a month and ₹49,000 once if you want your own separate environment. GST is added. These are the starting prices on our website; your written quote is what counts" |
| 2 | Is the AI extra? | "Yes, and optional: 300 answers a month for ₹699, 1,000 for ₹1,499 or 3,000 for ₹3,499. An answer above that is ₹1.50" |
| 3 | Which schools use it? | "You would be among the first." Never invent a school |
| 4 | Where is our data? | "In India: Amazon's data centre in Mumbai, with encrypted backups in Hyderabad" |
| 5 | Can another school see it? | "No. The database itself keeps each school apart" |
| 6 | Can your staff see our children? | "Not on their own. They ask, you approve, it is read only and it ends by itself, after 8 hours at most. The exception is a legal duty or a security emergency, and then you are told at once" |
| 7 | Do you keep Aadhaar numbers? | "No. Only the last four digits and the details as printed. A full number found in an upload is masked" |
| 8 | What do parents have to give? | "Nothing new. You decide what is kept and why. Parents have no login, and get messages only if they agreed" |
| 9 | What about the privacy law (DPDP)? | "It has notices, a register of requests and consent records. It does not replace your lawyer" |
| 10 | Does it submit to UDISE+ or the board? | "No. The portals give no such way. It checks the data and prepares sheets; your staff submit as they do today" |
| 11 | Are your formats official? | "They follow public guidance. Where a board has not confirmed one, the screen says so" |
| 12 | What if the internet goes? | "You need the internet to work in it. If the line drops while a teacher marks attendance, the marks stay on that device until they can be saved" |
| 13 | We use Tally. Must we stop? | "No. Tally stays your accounts. SchoolOS can read fee dues from it and never writes to it" |
| 14 | We already have school software | "Keep it. Does it tell you which Class X children the portal will refuse, and why? Start with that" |
| 15 | Where do the fees go? | "To your own account. We never hold your money" |
| 16 | What does WhatsApp cost? | "You pay Meta directly for messages from your own number. We add nothing. It needs setting up first" |
| 17 | Can the AI make things up or change something? | "It must show its source, and an answer without support is not shown. Still read the source. It cannot change a record" |
| 18 | Do you train AI on our data? | "No" |
| 19 | Can we leave, and with what? | "The owner can download all records, documents and the log at any time. If you leave, we delete your records within 30 days and give you a certificate. The log and the last backups are kept for up to a year" |
| 20 | Is it in Telugu? | "Staff screens and notices are in English today. The Telugu part is built but switched off" |
| 21 | How do we start? | "With the Excel list you have. An import can be undone for 24 hours. I will give you a date after I have seen your lists" |
| 22 | Is it safe? Has someone tested it? | "Owners, principals and office admins sign in with a second step. An outside security test is planned before the first school goes live." Say this only while it is true |
| 23 | Can it do buses, timetable or payroll? | "It can charge a transport fee. It does not plan routes, timetables or payroll" |

Where the answers come from: prices `apps/web/src/features/marketing/catalogue.ts` and the public
pricing page; data, Aadhaar, support access and leaving
[docs/08](../08-privacy-and-compliance.md) and the public security page; the rest
[Presenting SchoolOS, section 5](../guides/presenting-schoolos.md#5-hard-questions-honest-answers).
If you do not know an answer, write the question down and say when you will reply.
