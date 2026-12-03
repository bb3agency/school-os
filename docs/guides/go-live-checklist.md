# How-to: the go-live checklist

| Field | Value |
|---|---|
| Version | 0.1 · 2026-11-22 (draft for the pilot; wave F14) |
| Who | Owner, principal and office admin |
| Menu | **Overview** > **Go-live checklist** |
| Data | Train on a school made by `make seed-synthetic`; never on real records. |

The checklist shows what is left before the school runs on SchoolOS. Every line is counted from
your school's records each time you open the page: nothing is ticked by hand.

## Work through the checklist

1. Open **Go-live checklist**. The top line says how many steps are done.
2. Each step shows one status:
   - **To do**: select the step's button; it opens the screen that fixes it.
   - **Done**: select **View** to check it.
   - **Not needed**: that part of SchoolOS is switched off for your school.
   - **Not visible to you**: your role cannot open that screen; ask the principal or the owner.
3. Come back after each fix. The counts are read again when the page opens.

## The steps, in page order

| Step | Button | Usually done by |
|---|---|---|
| Academic year and structure | **Set up the structure** | Office admin or principal |
| Students imported (with their parents and mobile numbers, [office guide](office.md) section 1) | **Import students** | Office staff |
| Admission register reconciled | **Open the findings** | Office staff |
| Staff added and roles given (one by one, or all teachers from a sheet, [office guide](office.md)) | **Add staff** | Office admin |
| Staff register filled in | **Open the staff register** | Office admin or principal ([guide](staff-register.md)) |
| Class teachers appointed | **Appoint class teachers** | Principal |
| WhatsApp connected and parents opted in | **Set up WhatsApp** | Office admin ([join slips](join-slips.md)) |
| Fee heads and plans | **Set up fees** | Accountant |
| Certificate letterhead and serial numbers | **Fill in the letterhead** | Office admin |
| DPDP readiness | **Open DPDP readiness** | Principal or owner |
| Portal calendar reviewed | **Review the calendar** | Office admin |
| Documents uploaded for Ask | **Upload documents** | Office staff |

### Set up the structure in four steps

1. **Add academic year**: type the days your school opens and closes. The first year is made the
   current one.
2. **Add standard classes**: choose the lowest and the highest class you run, and whether you write
   Class X, Class 10 or 10th Class.
3. **Sections for many classes**: type the sections (A, B, C, or Rose, Lily) and untick the classes
   that have others. A school of 15 classes is done in one or two rounds.
4. Choose the class teachers, section by section.

For the next year, add the year and select **Copy sections of** the year before. Class teachers are
not copied.

**Not needed** appears, for example, for the staff register while it is switched off, for fees
when the school does not keep its fee ledger in SchoolOS, and for Ask when the school's AI setting
is off. The owner sees **Not visible to you** on the staff register step, because the owner does
not read the register.

## If something goes wrong

- **You cannot open the go-live checklist**: only the owner, principal and office admin see it.
- A step stays **To do** after you fixed it: reload the page; the counts are read fresh.
