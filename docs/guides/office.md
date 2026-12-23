# Office guide: office staff and office admin

English only; Telugu material is deferred ([ADR-0036](../adr/ADR-0036-english-first-telugu-hidden.md)).
All examples are synthetic. Start with the [common section](README.md#things-every-staff-member-should-know)
on signing in and "Confirm it's you".

## What your role can do

| Task | Office staff (clerk) | Office admin |
|---|---|---|
| Add and edit students (not identity fields) | Yes | Yes |
| Import a spreadsheet: upload, map columns, check rows | Yes | Yes |
| Import: **Add rows** and **Undo import** | No, ask the office admin | Yes |
| Run checks, resolve problems | Yes | Yes |
| Accept a problem as it is (waive) | No | Yes (confirm it's you) |
| Request a correction of an identity field | Yes | Yes |
| Approve a correction | No | No (principal or owner) |
| Prepare certificates | Yes | Yes |
| Collect fees at the counter | Yes | Yes |
| Request a fee concession | No | Yes |
| Draft parent notices | Yes | Yes |
| Send an approved notice on WhatsApp | No | Yes |
| Record WhatsApp agreement from a parent | Yes | Yes |
| Attendance | No | Yes (whole school) |
| Log privacy requests | No | Yes |
| Board and portal exports | No | Yes (confirm it's you) |
| Add people and give new passwords (**Users and roles**) | No | Yes (confirm it's you) |
| Ask the school | Yes | Yes |

Office admins must use two-step verification (MFA). Office staff may.

**Go-live checklist (office admin).** While the school is being set up, the home page shows how
many go-live steps are done and the next one. Open **Go-live checklist** to see every step (school
structure, students, the admission register checks, staff and roles, class teachers, WhatsApp and
parents' agreement, fees, the certificate letterhead, DPDP readiness, the portal calendar,
documents for Ask) with the count behind it. Each step marked **To do** has a button that opens the
screen that fixes it; **Not needed** means that part of SchoolOS is switched off for your school.
The numbers are counted from your records each time you open the page. Step by step:
[go-live checklist](go-live-checklist.md).

## People: add them, and help them sign in (office admin)

**One person.** **Users and roles** > **Add a person**. Type the **Full name** and tick what they do; for
teachers, tick their classes. SchoolOS chooses the sign-in name (for example `lakshmi.sunrise`); select
**Change** only if you want another one. Select **Add this person**. You get a slip with the sign-in name
and a **one-time password**: **Print the slip** and hand it over. The password is shown only now and works
for 7 days. At the first sign-in they choose their own.

- The **accountant** and a read-only **auditor** are added, and given new passwords, by the principal or an
  owner: they approve fee requests and see money reports that the office does not.
- **Email** is optional. With one, the person can get a new password themselves once they confirmed it (see
  below), and you may let SchoolOS send a link instead of printing a slip.
- **They already sign in to SchoolOS at another school**: select that line and type the sign-in name they
  tell you. They keep it and their password, and accept your school when they next sign in. If the list says
  **Invitation ended** before they answered, add them the same way again.

**All the teachers at once.** **Users and roles** > **Add a list of people**.

1. Copy the names from your sheet (one person a line: name, role, class) and paste them, or select **Take … people
   from the staff register**. Select **Put on the list**.
2. Look the list over: names, roles, classes. Nobody is added yet.
3. Select **Add … people** and keep the page open. Whoever could not be added stays on the list with the reason.
4. **Print all … slips**, cut them out and give each person theirs. If the page was closed too early, give a new
   password from the person's page.

**Somebody can't sign in.** Open the person under **Users and roles**. Their sign-in name is there. Make sure it is
really them, then:

| What happened | What to select |
|---|---|
| Forgot the password, or lost the slip | **New password**: another one-time password, or a link by email |
| Lost or changed the phone for two-step sign-in | **Take the phone off** (check in person that it is them) |
| Left a computer signed in | **Sign out everywhere** |
| SchoolOS tells them to wait | **End the wait** (5 times a day for one person), or let them wait: at most 30 minutes |
| The right password does not work, however long they wait | **New password**. After very many wrong tries SchoolOS takes the password only where they signed in before |

**After a new one-time password they confirm their email again.** Until then **Forgot your password?** sends them
nothing. Once signed in, they select their name at the foot of the menu > **Your account**, send themselves the link
to confirm the email, and open it. This protects them: an address somebody else had put there stops working.

**"Too many attempts" for many people at once.** Somebody typed many wrong names on the school's network. Whoever
signed in from the school before and types their own password right still gets in. Others wait a few minutes.

The person and the school's owners are told about a new password and a phone taken off. You can't do it for
yourself (use **Your account**), for someone with more access than you (ask an owner), or for someone who also
works at another school; the page says who can help. Another school's invitation that they have not accepted does not
stop you; it ends when you give them a new password or take the phone off, and that school can invite them again.

**Nobody from SchoolOS or the school ever asks for a password.** Don't send one-time passwords on WhatsApp groups.

## Find a child, admit a child

**Find.** Open **Students** and type: the cursor is already in the box. Any of these works, also a little
wrong: `sai 9b`, `lakshmi tenali` (child and village), `sai venkateswarlu` (child and father), the admission
number or only its last part (`457` for 2019/0457). Each row shows the father, the village and the roll number,
so you know which Lakshmi it is.

**Admit.** Write the child in the paper register first. Then **Students** > **Add a student**, top to bottom as on
the form:

1. The next admission number and today's date are filled in. Check the number against the register.
2. Choose the class and section, type the name as in the register and the date of birth. The date appears in
   words: read it back to the parent.
3. Type both parents' names and mobile numbers. Is a brother or sister here? When the number is on record, SchoolOS
   names the child: select **Brother or sister: use the same parents**. A number changed later changes for all of them.
4. Somebody else looks after the child? Select **Someone else looks after the child** and say who (Grandmother, Uncle).
5. **From another school**: the PEN, the school, the class and the number and date of its TC.
6. The other columns (identification marks, mother tongue, community, blood group) are optional and can wait.
7. **Add student**, or **Add and type the next child** when more families are waiting: the class and the date stay.

**"Is this child already here?"** means a record with a like name and the same birthday or father, also of a child who
left. Open it and compare before you add a second one. For a child who came back: **Change status** to Studying on the old
record, then **Put in a section**.

**Empty fields of an older record.** On the student's page select **Fill in empty fields**, choose the paper you copy
from, type what it says and **Save** once. A name or date already in the register still needs a correction request.

## 1. Onboarding: import the admission register

Use this at the start, and whenever you get a fresh list from your old software.

1. Open **Imports** and select **Upload a spreadsheet** (Excel or CSV).
2. **Upload**: choose the file, or drag it on the box, then select **Upload and read the file**.
3. **Map columns**: for each column, choose which field it fills (for example "Adm. No." fills the
   admission number). If you import the same layout again, use **Save as a template** and next time
   **Fill in from a template**.
4. **Check rows**: select **Check the rows**. Checking saves nothing to student records.
5. Look at the rows with errors. Fix them in the spreadsheet and **Upload the file again**.
6. **Add** (office admin): select **Add rows**, read the summary, then confirm.

**Parents and mobile numbers.** Keep these columns in the file: **Father's name**, **Father's mobile
number**, **Mother's name**, **Mother's mobile number**, and if needed **Guardian's name**,
**Guardian's mobile number** and **Main contact** (Father, Mother or Guardian). If your list has one
number for the family, use a column headed **Contact No**. The blank template has the columns.

- The father's and mother's names fill the admission register value and also add them as the
  student's parents. Certificates use the register value.
- **Class admitted** and **Present class** are two columns. The first is the class the child joined in; only the
  second puts the child into a class today. A class with one section needs no section column.
- Headings over two rows, a heading on every printed page, `14.03.12`, `14th March 2012`, `K. Ravi S/o K. Rao` and a
  surname in a column of its own are read. Where SchoolOS had to read between the lines, the row says so: check it.
- **BC-B** in the category column is kept as the community (BC-B) and as OBC for UDISE+.
- Format the number columns as **Text** in Excel before you type. If Excel shows `9.87E+09`, the last
  digits are lost: type the number again.
- The same name with the same number on several rows is one parent with several children. A shared
  number with different names stays separate people.
- A parent already on record is never changed. A missing number is filled in. If the number is
  different, the row shows a warning and the recorded number stays. If the name is different, you
  decide: correct the student's page or the file.
- A number does not sign anyone up for WhatsApp. After adding, select **Print join slips** so
  parents can agree ([join slips](join-slips.md)).
- If the columns show **Not imported**, you can't change students' parents. Ask the office admin.

Importing the same file again adds nothing twice, so you can fix the rows with errors and upload the
whole file again.

**A list from transfer certificates.** The admission number on a child's transfer certificate is
the previous school's number. SchoolOS saves it as that, and never uses it to find the student. Add
the child to the admission register first. Then put a column headed **Our admission number** (or the
PEN) in the file. A row without either, or with a number nobody here has, is not added, and the page
says what to add. A transfer certificate list never creates a student.

**Numbers for students already here.** You also need permission to see restricted details of that
student. Without it the row shows an error and nothing of it is added; ask the office admin.

**The 24-hour undo.** After rows are added, the import page shows "If something is wrong, you can
undo this import until …". Select **Undo import** to remove what it added. Undo is refused once the
24 hours have passed, when someone has already changed or checked those records, when a parent it
added was changed or used (a join slip, a message, another child), or when an earlier value cannot
come back (the message says why). Nothing changes then; correct individual records
instead. A value that the undo took back can be entered again as if it was never there; a name or
date that was already on the register still needs a correction request. Undoing more than 50 rows
runs in the background: the page says so, and you get a notice when it is done or was refused.

**Register photos.** Reading photographed register pages is not switched on for schools yet (no
reading service is chosen). Until it is, type the register into a spreadsheet and import it. Once
it is on, every read value waits in a verification queue for a person to confirm it.

### If something goes wrong

- "Some rows have errors": the rows marked with errors are not added. Fix them in the file and upload
  it again.
- "The file was blocked": the virus check stopped it. Save the sheet again from Excel and retry.
- "you can't add new students": your role cannot create students; ask the office admin.
- "The 24 hours to undo have passed": correct the records one by one, or ask the principal.

## 2. Checks, readiness and the portal calendar

**Check before submitting** lists every mismatch SchoolOS finds between your records and other
sources (admission register, Aadhaar as printed, UDISE+, board registration).

1. Open **Check before submitting**. **Blockers** must be fixed before a portal submission;
   **Warnings** are worth checking.
2. After each import, start a fresh check with **Start check** (on **Check student records**).
3. Open a problem. Read **What was found**, **Values from each source** and **How to fix it**.
4. Fix it in one of three ways:
   - The record is wrong in an identity field: select **Request a correction** (section 3).
   - You corrected it some other way: select **Resolve**, write **What was done**, and confirm.
     Resolving a blocker asks you to confirm it's you.
   - The values are right as they are (for example a known spelling difference): office admin
     selects **Accept as it is** and writes why. This asks you to confirm it's you.
   After **Resolve** or **Accept as it is** the next problem of your list opens by itself. **N** and
   **P** on the keyboard open the next and the previous one.
5. Many children with the same harmless difference (Aadhaar without the surname, Laxmi and
   Lakshmi): choose it under **Name difference** and **Apply**, tick the children (or the box at
   the top), select **Accept as they are** and one of the **Usual reasons**. Only warnings can be
   decided together; each blocker needs its own look.
6. To finish one child at a time instead, choose **One student at a time** above the filters.

A name with a part left out is a warning, not a blocker: the child is most likely the same. But
UDISE+, APAAR and the AP SSC roll compare with Aadhaar letter for letter, so **Board readiness**
still shows the child as not ready. Accept it there only if the school has decided so.

Nothing on the student's record changes when you resolve or accept. The next check looks again;
if the same problem is found, it comes back.

**Board readiness** shows, for each board or portal, how many students are ready. Select
**Start the check** to refresh it. Open a section to see each student; **Print parent slip** or
**Print slips for this section** gives slips for parents to correct their details.
**Print list for the class teacher** is one list by roll number of what each child must bring
(an Aadhaar copy, or the corrected one), with a box to tick. It shows nothing from Aadhaar.

**Portal calendar** lists portal windows (UDISE+, board registration, the AP SSC exam fee and
similar) and the school's own deadlines (**School administration**: recognition renewal on PSIS,
CBSE SARAS and OASIS, the DPDP duties; **RTE admissions**: the lottery rounds). Dates marked
"Expected dates are not official" come from last year. When the circular arrives, select
**Confirm the dates**, type the dates and choose **Who owns the work**. That person gets a task and
reminders 30, 14, 7 and 1 days before the window closes (some windows remind on other days). **Add
our own event** adds a school date. Before paying the AP SSC exam fee, open **Board readiness** and
fix what is not ready: the board takes its data from UDISE+.

**UDISE+ corrections** lists the names, dates of birth and gender that are wrong in UDISE+
(the school cannot change them there; the MEO office does). Choose the check, then:

1. Select **Prepare request**. Every correction not yet asked for goes into one request. Nothing in
   the school's records changes.
2. The principal or office admin opens the request and selects **Print letter for the MEO**, then
   **Open letter to print** (it asks you to confirm it's you). The letter lists each student's PEN,
   the value in UDISE+, the correct value and the evidence the school holds. It never shows an
   Aadhaar number, only "Matches Aadhaar: yes/no".
3. After you hand it over, select **Record as sent**, the date and the office.
4. Import the UDISE+ student list again later: each line shows **Corrected** or **Still wrong**.
   Then select **Mark done** (or **Mark rejected**).

**Letters to fix owners** prints the other letters a readiness difference needs (FA-08). They are
fixed templates filled from the school's records, not written by AI, and nothing in the records
changes:

1. **Letters to parents (Aadhaar update)**: one letter per student whose Aadhaar card does not
   match the school's record. It names the detail, the value in the school's record and what
   differs, and asks the parent to update Aadhaar at an Aadhaar centre and bring a copy back by a
   date. **What to take** names the papers for each detail (for a date of birth only the birth
   certificate). It never shows the Aadhaar number or the Aadhaar details. Select **Print letters for this
   section** or **Print letter** for one student, then, after handing them out, **Record letters
   given**: the follow-up list then shows the parent as contacted by letter.
2. **Letter to the board office**: the board registration corrections in one table. The principal
   or office admin chooses who it is addressed to, selects **Prepare the board letter** (it asks
   you to confirm it's you) and **Open the board letter**; after sending it, **Record letter
   sent**.

**APAAR on board forms** (Findings > Board and portal readiness, the line "APAAR on board forms"
under the counts) lists, for each Class IX-XII section whose board form asks for the APAAR ID
(CBSE registration and list of candidates), the students the form would reject today and why:

- **No consent decision recorded**: print the consent form (it offers refusal) and record the answer.
- **Consent given, no APAAR ID**: create it in the UDISE+ portal, then record and verify it on the
  student record.
- **UDISE+ and Aadhaar details differ**: generation fails until they match; the line says who fixes
  it (the parent: print the letter; UDISE+: the correction to the MEO; the register: a correction
  request).
- **APAAR ID not verified**, **not 12 digits** or **on two records**: check it against the portal.
- **Refused (recorded)**: the parent's choice. Use the board's code for a refusal (REFUSED). Do not
  ask the parent again.

Select **Print the list** (all sections) or **Print this section** for an A4 copy with a "done"
column. The board rules are marked "not yet confirmed" until a school checks them on the portal.
AP State Board and CISCE classes show as "not applicable". No APAAR ID or Aadhaar number is shown.

**Importing the UDISE+ student list.** Upload the Excel file as downloaded from the UDISE+ Student
Module; you do not need to add an admission number column. SchoolOS finds each row's student by
PEN, then by the same name, date of birth and class. **Matched by** says how. A row marked
**Choose the student** found no single student: select **Choose student** and search by name or
admission number, or **Skip row**. The import never creates a student and never changes the
admission register; UDISE+ values are kept beside it for the checks.

## 3. Correction requests (two people)

Identity fields (name, date of birth, parent names and similar) are never changed directly.

1. Open the student and select **Request a change** next to the field, or open the problem on
   **Check before submitting** and select **Request a correction**. (You can also start from
   **Correction requests** → **Request a correction**.)
2. Under **What to correct**, choose the field and type the **Correct value** exactly as on the
   evidence document.
3. Under **Evidence**, select **Upload a file now** and attach a scan of the certificate or register
   page.
4. Select **Send for approval**. The principal or owner approves or rejects it.
5. Watch **Correction requests**. A rejection shows the reason; fix and send a new request.

### If something goes wrong

- "Someone else must decide this": you cannot approve your own request.
- "A request is already waiting": open the waiting request instead of making a new one.
- "Remove the Aadhaar number": never type full Aadhaar numbers in any field.

## 4. Certificates

1. Open the student and select **Issue a certificate**.
   From **Certificates** you can also type the child's name under **Find the student**: you see what
   was already given, and **Issue a certificate**.
2. Under **Which certificate?**, choose transfer certificate (TC), bonafide, study or conduct.
3. Fill in **Details for this certificate**. Check **What it will print**.
   - **Bonafide:** choose the purpose. If that office wants something besides (an Aadhaar centre
     wants UIDAI's own form), SchoolOS says so. For **Other**, type the purpose: only your words are
     printed.
   - **Study:** every year is printed with its class. For years before your records in SchoolOS, type
     the class from the admission register, or select **Fill … years, counting back one class a
     year** and check each one. Choose **Conduct and character** too if a "study and conduct
     certificate" is wanted.
   - **TC:** select **Fill in all … values from SchoolOS**, check them, then type the rest. After the
     first TC of a class, its subjects, languages and medium are offered for the next child.
4. If **Fix these first** appears, the certificate cannot be issued until those problems are fixed
   (usually open blockers on **Check before submitting**).
5. For a TC, select **Send for approval**: the principal approves and issues it. For other
   certificates, select **Issue certificate**.
6. Open the certificate and use **Open print view** to print it on your usual paper. For another way
   once, use the **Print** card: half a sheet, your printed letterhead, a copy for the office file
   (the person who collects the certificate signs on it), a box for a photograph, or a space for the
   MEO or DEO when a school in another state asks for a counter-signature. A certificate with more
   on it than half a sheet or A5 holds (long names, several years of study) prints on a whole sheet.

**A child who came back and leaves again** gets a second TC in the same way. The first one stays
valid, because the other school has it; the admission and withdrawal register shows both numbers.

**A whole class.** On **Certificates**, tick the ones you want and select **Print … certificates
together** (at most 60). After issuing for a government scheme there is **Print all**, or one button
for each 60 of a larger class.

**Your paper, logo and numbers** (office admin or principal, **School settings**). **Certificate
letterhead** has the address, recognition, phone and the mandal and district; the logo is the one of
the report cards. Under **Transfer certificate format**: choose the Andhra Pradesh or the CBSE
layout; **Paper for certificates** says plain paper or your printed letterhead (measure the top with
a ruler); **Certificate numbers** carries on from your book if you already used numbers this year.
Set it before the first certificate is issued: it cannot be changed afterwards.

**Registers for binding.** On **Registers** choose A4, legal or A3. The pages are numbered and the
last one has a line for the principal to sign.

A TC takes the student off the rolls ("The student leaves the rolls"). For a lost certificate,
use **Issue a duplicate**; a certificate issued by mistake can be cancelled. Both are recorded in
the registers.

## 5. Fees counter

Only if your school uses SchoolOS for fees.

1. Open **Collect fees**. Press **/** or **F2** to jump to the search box.
2. Type at least two letters of the name or the admission number (for example SYN-0042). Use the
   arrow keys and **Enter**.
3. Check **What is due**. The amount starts with what is overdue, or the next instalment; choose
   **Everything** or type what the parent pays.
4. Choose **Paid by**: **C** cash, **Q** cheque, **B** bank transfer, **U** UPI, **D** card machine. For UPI, type the
   12-digit **UPI reference (UTR)** from the parent's phone.
5. Select **Save and print**, then **P** to print. Hand over the receipt, then **N** for the next
   student.

A wrong receipt is never edited. Open it on **Receipts** and select **Request cancellation**; the
principal or accountant approves. If "Today's collection is closed" appears, the accountant has
closed the day; receipts start again tomorrow.

**Brothers and sisters paying together.** If the student shares a parent or guardian with other
children on their student records, a **Family** box lists them with what each owes now. Type the
amount paid for each child (or **Fill in everything due**), choose cash, cheque, bank transfer or
card machine and select **Save receipts**: one receipt is saved for each child, all together. Then
**Print all receipts** prints them in one go, and the **hand-over slip** lists them all. One UPI
payment for all the children: choose bank transfer and type its 12-digit UPI reference. A child who is missing from the box is not linked
to the same guardian; add the guardian on that child's record.

Office admins can also **Request concession** on a student's fee account; a second person approves.

**A parent asks what is due.** Open the student's record and the **Fees** tab: each year's fee
account with the balance due and what is overdue. Select **Open account** for the dues, statement
and receipts. See [the student's Fees tab](fees-before-exams.md#the-students-fees-tab).

### UPI Autopay link for a parent

If your school offers UPI Autopay: open the student's fee account, the **Autopay** tab, then
**Make Autopay link** and choose the parent. Copy the link (it is shown only once and works for
7 days) and give it to that parent only. The parent opens it, checks the monthly amounts and
approves in their UPI app. They can stop Autopay at any time.

## 6. Parent notices and WhatsApp

1. Open **Parent notices** and select **Start a notice**. Describe what the notice is about. Do not
   include personal details.
   For the notices every school sends, select **Start empty** and choose one under **Start from a
   usual notice**: holiday, school closes early, half-day school, parent-teacher meeting, exam,
   results, fee last date, late bus, health check or vaccination, function. Fill in every blank such
   as `[date]`; a notice with a blank left in it cannot be approved. Put the day in the title: it is
   what parents see in WhatsApp before they open the notice.
2. AI drafts the notice. Edit the text, then **Save draft**.
   On a notice you are writing, **Draft with AI** writes a first draft from a circular or from a
   few lines you type, and shows which part of the source each sentence came from (select the
   number after a sentence). Sentences the source does not support are left out. Check every
   sentence, then **Use this draft**: it only fills the notice; nothing is saved or sent. Tick
   **Also write the short WhatsApp line** to get a title that fits the WhatsApp message.
   **Settings > AI and your data** says what the AI receives and where it runs.
3. The principal or owner checks it and selects **Approve notice**.
4. On the approved notice, either **Print (A4)** or (office admin) use **Send on WhatsApp**:
   choose the sections, select **Check who will get it**, read the cost and who is skipped, then
   **Send to … parents**.
5. **Messages** shows delivery. **Withdraw notice** stops the parent link and cancels messages not
   yet sent.

Only parents who agreed get WhatsApp messages. To record a parent's decision, open the student,
find **WhatsApp messages**, select **Record a decision**, choose **Messages about**, the
**Decision** and its date, then **Save**. **Print join slips** on **Messages** prints slips
parents can use to join, for a whole section or for chosen students: see
[join slips](join-slips.md).

To stop a parent link sent by mistake, open **Messages**, find the message and select **Stop link**.
This cannot be undone.

## 7. Circulars and tasks

1. Open **Circulars** and select **Add a circular**. A PDF is fine, and so is a photo from WhatsApp.
2. Choose the file and write what it is about ("SSC nominal rolls: DEO circular"). Names like
   "scan0012" help nobody later.
3. Under **Who will act on it** choose the person and the **Last day**, then **Add the circular**. They
   are told in SchoolOS the same day and reminded before the last day. You can also do this later on the
   circular's page with **Give it to someone**.
4. If the file has typed text, SchoolOS reads it and shows **What the circular says** and **Suggested
   deadlines**: for each one **Confirm as task** or **Dismiss**, then **Mark as dealt with**.
5. Photos and scans are not read by AI. Read them yourself; for one that needs nothing, select **I have
   read it, nothing more to do**.

The list starts with the circulars **Not dealt with**; **All** also shows who has each one and until when.
Your own work is on **Home** and on **Tasks**.

### Find anything while the phone rings

Press **Ctrl K** (or select **Search or jump to** at the top) and type what you have:

- part of the child's name, the father's name or the admission number;
- the caller's whole mobile number (only for staff who may see parents' numbers);
- "receipt 412", "TC 38" or the whole number printed on the paper;
- words of a circular's title or the office that sent it;
- what you call the page: "day book", "defaulters", "bonafide", "holidays".

**Enter** opens the first line.

## 8. Attendance (office admin)

See the [class teacher guide](class-teacher.md#1-attendance): office admins can mark and print
attendance for every section. When a class teacher is away, whoever takes the class sends you the
absent roll numbers on a slip: open the section, type them (`3 7 22`), **Mark absent**, save.

**Every morning: the whole school on one page.** Under **Show** choose **All classes**. You see how
many children came, which classes are not marked yet, the children to ask after with how many days
in a row they are absent, and the strength of each class. **Print the day's list** gives the A4 copy
for the principal or the board. Select a child's name for the record with the parents.

## 9. Ask the school

1. Open **Ask the school**, type your question (for example "How many students in Class VII-B have
   no date of birth recorded?") and select **Ask**.
2. Read the answer and its **Sources**. Open a source to check it.
3. If the answer is "Not found in the school records you can access", SchoolOS did not guess: the
   records you may see do not hold it.
4. Tell us with **Was this answer helpful?**.
5. **Search documents** searches the school's documents without AI.

Office admins can **Save as verified answer** for questions staff ask often.

## 10. Privacy requests (office admin)

When a parent asks to see, correct or delete their child's data, or complains:

1. Open **Requests and complaints** and select **Log a request**.
2. Fill **What they asked for**, **Who asked**, **Who it is about**, **Received on** and
   **What they asked** (in their words; never an Aadhaar number). Record
   **How you checked who they are** now or later.
3. Select **Log the request**, then **Print acknowledgement** and hand it over.
4. The request shows a **Due** date. The principal or owner decides. If the person withdraws, use
   **Mark as withdrawn**.

**Recording a consent** (the student's **Consents** tab, or **APAAR consent**). When a parent
agrees, choose **How the parent was checked**: **Parent or guardian on the admission record** (choose
them in **Parent or guardian on the record**) or **Saw an identity document showing they are an adult**. Do not
write down any ID number. This is the check DPDP Rule 10 asks for; the consent cannot be saved
without it. A refusal needs no check.

## Cheat sheet (print this page)

**Office staff and office admin** · SchoolOS · synthetic examples only

| I want to… | Go to | Press |
|---|---|---|
| Import the admission register | **Imports** | **Upload a spreadsheet** → **Check the rows** → **Add rows** (admin) |
| Undo an import (24 h) | **Imports** → the import | **Undo import** (admin) |
| See mismatches | **Check before submitting** | **Start check** |
| Fix a mismatch | the problem | **Request a correction** / **Resolve** / **Accept as it is** (admin) |
| Fix a name or date of birth | student page (**Request a change**) or problem | evidence → **Send for approval** |
| See portal readiness | **Board readiness** | **Start the check**, **Print parent slip** |
| Set portal dates | **Portal calendar** | **Confirm the dates** → **Who owns the work** |
| Issue a certificate | student page | **Issue a certificate** → **Send for approval** (TC) / **Issue certificate** |
| Take a fee | **Collect fees** | **/** search → **C/Q/B/U/D** → **Save and print** |
| Fix a wrong receipt | **Receipts** | **Request cancellation** |
| Notice to parents | **Parent notices** | **Start a notice** → **Save draft** → (approved) **Send on WhatsApp** |
| Record a parent's WhatsApp yes/no | student page | **Record a decision** |
| Add a circular | **Circulars** | **Add a circular** → person and last day → **Add the circular** |
| Find a child, receipt or paper | anywhere | **Ctrl K**, type it, **Enter** |
| Ask a question | **Ask the school** | **Ask**, check **Sources** |
| Log a privacy request | **Requests and complaints** | **Log a request** → **Print acknowledgement** |

**Remember:** never type an Aadhaar number · nothing changes an official record without a person ·
"Confirm it's you" → your password → **Confirm** · leaving the desk → **Lock now** · stuck → **Support**.
