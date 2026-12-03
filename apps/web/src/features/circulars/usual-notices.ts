/**
 * The notices every school sends (FR-FIT-088): a ready text for each, to fill in and change. Every
 * detail only the school knows is a blank in square brackets, and a notice with a blank left in it
 * cannot be approved. The title is written to stand alone: it is what the WhatsApp message shows,
 * so a parent who does not open the link still knows the day and what it is about.
 *
 * Written for utility messages (facts about the school day, nothing promotional) and for parents:
 * short, with the day and the time in lines of their own. English, like every notice (ADR-0036).
 */

export const USUAL_NOTICES = [
  "holiday",
  "early_close",
  "half_day_school",
  "meeting",
  "exam",
  "results",
  "fee_due",
  "bus_late",
  "health",
  "function",
] as const;
export type UsualNotice = (typeof USUAL_NOTICES)[number];

export const USUAL_TEXTS: Record<UsualNotice, { title: string; body: string }> = {
  holiday: {
    title: "Holiday on [date]",
    body: `The school is closed on [date and day] for [festival or reason].

Classes start again on [date and day] at the usual time.`,
  },
  early_close: {
    title: "School closes at [time] on [date]",
    body: `On [date and day] the school closes at [time] because of [reason].

Please collect your child by [time]. School buses leave at [time].`,
  },
  half_day_school: {
    title: "Half-day school from [date]",
    body: `From [date and day] the school works for half a day because of the summer heat.

Timings: [start time] to [end time]
Buses come [how much] earlier in the morning.

Please send a water bottle and a cap with your child.`,
  },
  meeting: {
    title: "Parent-teacher meeting on [date]",
    body: `The parent-teacher meeting of [classes] is on [date and day].

Time: [from] to [to]
Place: your child's classroom

Please come yourself and meet the class teacher. If you cannot come at this time, call the school office.`,
  },
  exam: {
    title: "[Exam name] starts on [date]",
    body: `[Exam name] for [classes] is from [first date] to [last date].

Time: [from] to [to]
The time table has been given to your child.

Please see that your child comes every day, reaches the school by [time] and brings a pen, a pencil and a geometry box.`,
  },
  results: {
    title: "[Exam name] results on [date]",
    body: `The results of [exam name] for [classes] are given on [date and day].

Time: [from] to [to]

Please come and collect the progress report from the class teacher. Sign it and send it back by [date].`,
  },
  fee_due: {
    title: "[Term] fee: last date [date]",
    body: `The [term] fee is to be paid by [date].

At the school office: [from] to [to] on working days
Please bring the fee card and keep the receipt.

If you have already paid, please ignore this notice.`,
  },
  bus_late: {
    title: "Bus on route [route] is late today",
    body: `The school bus on route [route] is about [minutes] minutes late [this morning or this evening] because of [reason].

Please wait at the stop with your child. For questions, call the school office.`,
  },
  health: {
    title: "Health check and vaccination on [date]",
    body: `A team from [hospital or health centre] comes to the school on [date and day] for children of [classes].

What is given: [vaccine, tablet or check-up]

It is given only to children whose parents sign the form sent home with them. Please send the signed form by [date]. Write on it if your child is ill, has an allergy or has already had it.`,
  },
  function: {
    title: "[Annual day or sports day] on [date]",
    body: `You are invited to our [annual day or sports day] on [date and day].

Time: [from] to [to]
Place: [place]

Children taking part must reach the school by [time] in [dress].`,
  },
};

const BLANK = /\[[^[\]\n]{1,60}\]/g;

/** The blanks still to fill in, each once, in the order they stand. */
export function blanksLeft(...texts: readonly string[]): string[] {
  return [...new Set(texts.flatMap((text) => text.match(BLANK) ?? []))];
}
