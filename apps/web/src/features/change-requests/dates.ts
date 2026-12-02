/**
 * Dates as the office types them, in the school's `date_format` (FR-TEN-012; PRD §8 default
 * DD/MM/YYYY) ↔ the API's YYYY-MM-DD. Plain module; the rules live in `@/lib/date-format`.
 */
export { typedDateToIso as displayDateToIso } from "@/lib/date-format";
export { todayInIndia } from "@/lib/days";
