/**
 * A date as the admission register and a TC write it under the figures ("Fourteenth March Two
 * Thousand Twelve"), so that the person typing can read it back to the parent and catch 03/04
 * typed for 04/03. Word for word what `date_in_words` in `app/certificates/templates.py` prints;
 * English on purpose, like the printed line.
 */
const words = (text: string): readonly string[] => ["", ...text.split(" ")];
const ONES = words(
  "One Two Three Four Five Six Seven Eight Nine Ten Eleven Twelve Thirteen Fourteen Fifteen " +
    "Sixteen Seventeen Eighteen Nineteen",
);
const ORDINALS = words(
  "First Second Third Fourth Fifth Sixth Seventh Eighth Ninth Tenth Eleventh Twelfth Thirteenth " +
    "Fourteenth Fifteenth Sixteenth Seventeenth Eighteenth Nineteenth Twentieth",
);
const TENS = ["", ...words("Twenty Thirty Forty Fifty Sixty Seventy Eighty Ninety")];
const MONTHS = words(
  "January February March April May June July August September October November December",
);

const ISO = /^(\d{4})-(\d{2})-(\d{2})$/;

function day(value: number): string {
  if (value <= 20) return ORDINALS[value] ?? "";
  if (value === 30) return "Thirtieth";
  return `${TENS[Math.floor(value / 10)] ?? ""}-${ORDINALS[value % 10] ?? ""}`;
}

function belowHundred(value: number): string {
  if (value < 20) return ONES[value] ?? "";
  const ones = ONES[value % 10];
  return `${TENS[Math.floor(value / 10)] ?? ""}${ones ? `-${ones}` : ""}`;
}

/** `2012-03-14` in words, or null when it is no date. */
export function dateInWords(iso: string | null | undefined): string | null {
  const parts = ISO.exec(iso ?? "");
  const month = MONTHS[Number(parts?.[2])];
  if (!parts || !month) return null;
  const year = Number(parts[1]);
  const hundreds = Math.floor((year % 1000) / 100);
  return [
    day(Number(parts[3])),
    month,
    `${ONES[Math.floor(year / 1000)] ?? ""} Thousand`,
    hundreds ? `${ONES[hundreds] ?? ""} Hundred` : "",
    belowHundred(year % 100),
  ]
    .filter(Boolean)
    .join(" ");
}

/** Full years and months between two ISO dates, or null when the first is after the second. */
export function ageOn(birth: string, on: string): { years: number; months: number } | null {
  const from = ISO.exec(birth);
  const to = ISO.exec(on);
  if (!from || !to || birth > on) return null;
  const whole =
    (Number(to[1]) - Number(from[1])) * 12 +
    (Number(to[2]) - Number(from[2])) -
    (Number(to[3]) < Number(from[3]) ? 1 : 0);
  return { years: Math.floor(whole / 12), months: whole % 12 };
}
