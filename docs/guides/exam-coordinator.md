# Exam coordinator guide

English only; Telugu material is deferred ([ADR-0036](../adr/ADR-0036-english-first-telugu-hidden.md)).
All examples are synthetic. Start with the [common section](README.md#things-every-staff-member-should-know)
on signing in and "Confirm it's you".

You own two things: **exams and marks**, and getting student records **ready for board and portal
submissions** (board registration, UDISE+ and similar) before each window closes.

## What your role can do

- **Marks**: create exams, enter and import marks for every section, see results.
- **Subject teachers**: choose which teacher enters the marks of each subject in each section.
- **Subjects**: link old subject names in marks to the subject list.
- **Check before submitting**, **Board readiness**, **Portal calendar**: run checks, resolve problems,
  set portal dates and owners.
- **Correction requests**: ask for corrections (the principal approves).
- **Imports**: upload, check and add spreadsheets (for example a board registration list).
- **Exports**: pre-check sheets for boards and portals (confirm it's you).
- **APAAR consent** and **Consents**: see who has agreed.
- **Ask the school**, **Tasks**, **Documents**.

You cannot accept (waive) a problem as it is: ask the principal or office admin.

## 1. Exams and marks

**Create an exam**

1. Open **Marks**. Choose a **Section**.
2. Under **New exam**, type the **Exam name** (for example "Unit test 2") and the **Date**, then
   **Create exam**.

**Enter marks for one subject**

1. Choose the **Section** and the **Exam**.
2. In **Enter marks for one subject**, choose the **Subject** and type the **Maximum**.
3. Type each student's marks. Type **AB** for absent. Leave a box empty to skip a student. Press
   **Enter** or the down arrow to go to the next student.
4. Select **Save marks**.

**Add marks from a sheet**

1. Make a sheet: row 1 has the admission or roll number, then one column per subject; row 2 has the
   maximum marks; then one row per student (AB for absent).
2. Use **Add marks from a sheet** on **Marks**, choose the file, check the summary
   ("Read … marks for … students") and confirm. Nothing is saved until you confirm.

Class teachers enter marks for their own sections the same way. You see all sections.

**Subject teachers**

1. Open **School structure** > **Subject teachers** and choose the **Section**.
2. For each subject, choose the **Teacher** (people with the Teacher role) and select **Save
   teachers**. This is not a timetable: no periods or rooms.
3. That teacher now sees only these sections and subjects on **Marks**. They do not see
   attendance.

The subjects of each class come from **School structure** > **Subjects** (the principal or office
admin sets them up, starting from the board's usual subjects, which are not checked against this
year's board notices).

**Old subject names in marks**

Marks typed before the subject list keep the name as typed ("Maths", "maths"). On **Subjects**,
under **Old subject names in marks**, choose the subject each one belongs to, select **Check what
changes**, then **Link … marks**. The marks themselves stay the same, also in locked exams. If a
student has a mark under both names in the same exam, nothing is linked until you correct those
marks.

### Assessment schemes and report cards

Step by step, with the principal's and class teachers' parts: [report cards and progress cards](report-cards-and-hpc.md). The same guide covers progress cards (HPC, Classes I-VIII): you choose each class's format in **Progress card setup** and generate the cards on the **Cards** tab.

**Set up once a year** (Report cards > **Assessment schemes**):

1. Choose each class's scheme: AP State Board CCE (FA1-FA4 20%, SA1-SA2 80%), CBSE secondary (80 written + 20 internal) or CISCE basic. These are starting points SchoolOS has not checked against the board; change the weights only within the limits shown (together 100).
2. Under **What each exam counts for**, tag each exam with its type (for example FA1). Results are worked out from the marks of tagged exams only.

**Each term**:

1. Check the **Results** tab of each section.
2. On the **Report cards** tab, lock every exam listed (only the principal can unlock an exam later, with a reason).
3. Press **Generate report cards**. The cards wait for the principal's approval and the preview says DRAFT.
4. To correct something after approval, fix the marks (the principal unlocks the exam) or the remarks, lock again and press **Generate again**. The earlier PDFs are kept as versions.

**Board internal marks (CBSE Class X and XII, CISCE, AP SSC)**

Uploaded internal-assessment, practical and project marks are final on the board portal, so check
them first. The subjects and maximums come from public sources and are not yet checked against
the board's screen; compare them once.

1. On **School structure** > **Subjects**, make sure each subject of Class X or XII has its
   **board codes** (for example Mathematics: 041 and 241). The CBSE defaults already have them.
2. Open **Board marks pre-check** and choose the **Board upload**. For each component (for example
   **Internal assessment**), choose the **exam** whose marks are the board marks, then **Save
   exams**. Enter those marks out of the board maximum (for example out of 20): SchoolOS never
   converts marks.
3. Choose a **Section** and select **Run checks**. Fix what is listed (missing, absent, above the
   maximum, not out of the maximum) through marks entry.
4. When the marks are final, lock the exam on **Marks**. The sheet says **Final** only when every
   component has an exam and every chosen exam is locked; before that it says **DRAFT**.
5. Select **Download XLSX** (one sheet per subject) or **Download CSV** and type or upload from it
   on the board portal. SchoolOS does not upload anything.

**CBSE Class X second board exam (May)**

1. The office records each student's languages and subjects on **Board candidates** first.
2. On **Second board exam**, choose the Class X section, tick **Registered** and the subjects the
   student takes again (up to three, only the subjects offered), then save.
3. Problems show next to each student and as findings after **Run checks**. Download the list for
   the board's list of candidates.
4. After the results, choose the exams where you typed the first and second results to see which
   would count. This is information only: the rule is not confirmed.

## 2. Getting ready for a portal window

Work through these in order, starting at least a month before the window.

1. **Portal calendar**: when the circular gives the dates, select **Confirm the dates**, type the
   opening and closing dates, and set **Who owns the work** (often you). You get a task and reminders
   30, 14, 7 and 1 days before it closes. Dates marked "Expected dates are not official" are last
   year's pattern only.
2. **Check before submitting**: select **Start check**. Filter to the blockers for the board or
   portal. Open each problem and fix it (section 3).
3. **Board readiness**: choose the board or portal. Select **Start the check**. Open each section to
   see who is not ready and why. Use **Print slips for this section** to send parent slips home to
   correct details, and **Print list for the class teacher** for who must bring what.
4. **Exports**: when readiness is high, open **Exports**, choose **Pre-check before you submit**
   (**New pre-check**), choose the **Format** (the board or portal), then **Make the pre-check**.
   Confirm it's you, then download the file. Its "ready to enter" sheet lists the fields in the
   portal's order, so you can copy them in.

Every export is recorded in the audit log. Keep downloaded files on the office computer only, and
delete them after the submission.

## 3. Fixing a problem

On a problem's page you see **What was found**, **Values from each source** and **How to fix it**.

- The record is wrong in an identity field (name, date of birth, parent name): select
  **Request a correction**, type the **Correct value** exactly as on the evidence, attach the
  evidence with **Upload a file now** and **Send for approval**. The principal approves.
- You corrected it another way: select **Resolve** and write **What was done**. Resolving a blocker
  asks you to confirm it's you.
- The values are right as they are: ask the principal or office admin to **Accept as it is**.

SchoolOS never changes a record by itself. The next check looks again; a problem that is still there
comes back.

## 4. APAAR consent

**APAAR consent** shows, for each student, whether the parent's consent for the APAAR ID is recorded.
APAAR IDs print on certificates only when verified and consent is given. Ask the office to record
consents; you can see them.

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

## 5. Ask the school

Examples: "Which students in Class X have no board registration number?" or "When does the board
registration window close?". Check the **Sources** under each answer. "Not found in the school
records you can access" means there is no matching record you may see; SchoolOS does not guess.

## If something goes wrong

- "Type a number from 0 to …, or AB": a mark is above the maximum or not a number.
- "No students in this section": students are not placed in the section yet; ask the office.
- "Format not yet confirmed" on readiness: the board's format has not been confirmed by a school yet.
  Compare the pre-check with the portal before you rely on it.
- The export asks you to confirm it's you: type your password (and your code) and select **Confirm**.
- A correction is stuck: open **Correction requests** to see whether it was approved, rejected (with
  the reason) or has expired.

## Cheat sheet (print this page)

**Exam coordinator** · SchoolOS · synthetic examples only

| I want to… | Go to | Press |
|---|---|---|
| Create an exam | **Marks** | **New exam** → **Create exam** |
| Enter marks | **Marks** → section + exam | **Enter marks for one subject** → type (AB = absent) → **Save marks** |
| Import marks | **Marks** | **Add marks from a sheet** → confirm |
| Set a portal window | **Portal calendar** | **Confirm the dates** → **Who owns the work** |
| Find blockers | **Check before submitting** | **Start check** |
| Fix a name or date of birth | the problem | **Request a correction** → evidence → **Send for approval** |
| Mark a problem fixed | the problem | **Resolve** → **What was done** |
| See who is ready | **Board readiness** | **Start the check**, **Print slips for this section** |
| Make the portal sheet | **Exports** | **New pre-check** → **Format** → **Make the pre-check** → your password → **Confirm** → **Download** |
| Choose a class's scheme | **Report cards** | **Assessment schemes** → **Choose a scheme** → **Save scheme for** |
| Generate report cards | **Report cards** → section → **Report cards** tab | lock each exam → **Generate report cards** |
| Ask a question | **Ask the school** | **Ask**, check **Sources** |

**Remember:** start a month before the window · blockers first · never type an Aadhaar number ·
delete downloaded exports after use · leaving the desk → **Lock now**.
