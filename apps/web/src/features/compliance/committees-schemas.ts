import * as z from "@/lib/zod";

/**
 * The forms of this module (zod). Apart from ./committees-data, so a screen that only reads does not load
 * the validation library (FR-SHW-061).
 */

// --- forms ----------------------------------------------------------------------------------

/** The "set up a committee" dialog (FR-CMT-007); dates are yyyy-mm-dd strings. */
export const committeeFormSchema = z
  .object({
    kind: z.string().min(1, { error: "chooseOption" }),
    name: z.string().max(120, { error: "tooLong" }).optional(),
    term_start: z.string().min(1, { error: "required" }),
    term_end: z.string().optional(),
    list_document_id: z.string().optional(),
  })
  .refine((v) => v.kind !== "other" || (v.name?.trim().length ?? 0) >= 3, {
    path: ["name"],
    error: "tooShort",
  })
  .refine((v) => !v.term_end || v.term_end >= v.term_start, {
    path: ["term_end"],
    error: "endAfterStart",
  });

export type CommitteeInput = z.output<typeof committeeFormSchema>;

/** The "add a member" dialog (FR-CMT-010); adults only. */
export const memberFormSchema = z
  .object({
    category: z.enum(["staff", "parent", "external"], { error: "chooseOption" }),
    membership_id: z.string().optional(),
    name: z.string().max(120, { error: "tooLong" }).optional(),
    role: z.string().min(1, { error: "chooseRole" }),
    is_woman: z.enum(["", "yes", "no"]).optional(),
    phone: z.string().max(20, { error: "tooLong" }).optional(),
    from_on: z.string().optional(),
  })
  .refine((v) => v.category !== "staff" || !!v.membership_id, {
    path: ["membership_id"],
    error: "chooseOption",
  })
  .refine((v) => v.category === "staff" || (v.name?.trim().length ?? 0) >= 2, {
    path: ["name"],
    error: "tooShort",
  })
  .refine(
    (v) => !v.phone?.trim() || /^(?:\+?91|0)?[6-9]\d{9}$/.test(v.phone.replace(/[\s().-]/g, "")),
    {
      path: ["phone"],
      error: "invalidPhone",
    },
  );

export type MemberInput = z.output<typeof memberFormSchema>;

/** The meeting dialog (FR-CMT-019): attendees and action points come from `extra`. */
export const meetingFormSchema = z.object({
  held_on: z.string().min(1, { error: "required" }),
  minutes_text: z.string().max(10000, { error: "tooLong" }).optional(),
  minutes_document_id: z.string().optional(),
  attendee_ids: z.array(z.string()).max(100, { error: "invalid" }),
  action_points: z
    .array(
      z.object({
        text: z.string().max(300, { error: "tooLong" }),
        owner_member_id: z.string().optional(),
        due_on: z.string().optional(),
        done: z.boolean(),
      }),
    )
    .max(30, { error: "invalid" }),
});

export type MeetingInput = z.output<typeof meetingFormSchema>;
