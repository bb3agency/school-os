# Admissions desk: office guide

| Field | Value |
|---|---|
| Version | 0.1 · 2026-11-15 (draft for the pilot) |
| Decision | [ADR-0061](../adr/ADR-0061-admissions-enquiry-register.md), lead decision D89 (PO to confirm) |
| Who | Office staff and office admin (record and follow up), principal and office admin (admit), owner and principal (reports) |
| Data | Every example is synthetic ("Synthetica", class VII). Never train with a real family's details. |

The admissions desk is where the office keeps every family that asks about a seat, calls them
back on time and admits the child without typing the parent's details again. It is **off** until
the principal or owner turns it on.

## 1. Turn it on (principal or owner)

1. Open **Admissions settings** in the menu.
2. Switch on **Keep the admission enquiry register in SchoolOS**.
3. Type the seats of each class (how many children the class can take). Leave a class empty for
   no limit. Press **Save settings**. SchoolOS may ask you to confirm with MFA.

## 2. What to tell the family (read this out)

> "We will keep your name and phone number to call you about the admission and to confirm a
> visit. We do not use them for anything else and we delete them if your child does not join."

Ask before you tick **WhatsApp confirmation**: "May we send the visit time to this number on
WhatsApp?" Tick it only if they say yes.

## 3. Record an enquiry (under a minute)

1. Open **Admissions**. The cursor is already in **Child's first name**.
2. Type the first name only, choose the class, type the parent's name and mobile number, choose
   **How they came to us** (walk-in, phone call, WhatsApp, referred by a parent or staff,
   signboard or pamphlet, social media, other). Tab moves to the next field; **Enter** saves.
3. Optional: the next follow-up date, who follows it up, a short note. **Never** write an Aadhaar
   number, health or caste details in the notes.
4. After saving, SchoolOS tells you if an enquiry looks the same (same phone, similar name) or if
   the phone belongs to a current parent. Nothing is merged: open them and decide.

## 4. Follow up every day

- **Follow-ups due** lists today's calls and the overdue ones, earliest first. A notice arrives
  every morning with how many are due (never names).
- On an enquiry press **Log a call**, choose what happened and set the next date.
- Press **Move stage** as the family moves on: contacted, visit scheduled (date and time),
  visited, application, interaction scheduled, seat offered, admission fee paid. If they will not
  join, choose **Closed, not joining** and the reason.
- **Send WhatsApp confirmation** sends only the visit or interaction time, only if the family
  agreed. Otherwise call them. SchoolOS never sends promotional messages. If you move the visit or
  close the enquiry before the message has gone out, it is not sent: send a new one for the new time.
- Same child twice? On the newer enquiry press **This is the same child**: it is closed as a
  duplicate, the other one stays.
- A current parent's phone? Press **Link as sibling** so the admission links the existing parent.

## 5. Admit (principal or office admin)

1. First write the child in the physical **admission register**.
2. On the enquiry press **Admit**. SchoolOS proposes the next admission number of your register:
   check it against the register and change it if needed.
3. Type the full name and the other details exactly as written in the register, choose the section
   if you know it. Today is filled in as the date of admission. Say whether the parent who enquired is
   the father or the mother: the name goes into that box; correct it if the register has it differently.
4. With fees on, tick **Take the admission fee now**, choose the plan, type the amount and the
   mode. A receipt is issued as at the fee counter.
5. Press **Admit and create the student**. Open the student record and select **Fill in empty fields**
   for the rest of the form (identification marks, village, community, previous school).

## 6. Reports (owner and principal)

**Reports** shows how many enquiries came from each source, how many were admitted, the stages,
classes and weeks, and why families did not join. The owner sees counts only. There is nothing to
download: families' details stay in SchoolOS.

## 7. What happens to the details later

Enquiries that did not lead to an admission are deleted 12 months after the admission season.
For admitted children, the parent's name and phone are removed from the enquiry at the same time;
the student record keeps them. A parent can ask to see or delete their enquiry through a privacy
request.

## Cheat sheet (print this page)

| I want to… | Do this |
|---|---|
| Record a walk-in | **Admissions** → type → **Enter** |
| See today's calls | **Admissions** → **Follow-ups due** |
| Note a call | Enquiry → **Log a call** |
| Book a visit | Enquiry → **Move stage** → Visit scheduled → date and time |
| Confirm on WhatsApp | Enquiry → **Send WhatsApp confirmation** (only if the family agreed) |
| Admit | Write the register first → Enquiry → **Admit** |
