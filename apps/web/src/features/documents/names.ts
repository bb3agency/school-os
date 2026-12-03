/**
 * A title from a file's name, when the name says something (FR-FIT-123). "DEO_Circular-SSC_nominal
 * rolls.pdf" does; "scan0012.pdf", "IMG-20261203-WA0007.jpg" and "Document (3).pdf" say nothing to
 * the next person, so the box stays empty and a person writes what the paper is about.
 */

/** Words scanners, phones, WhatsApp and browsers put into names by themselves. */
const MACHINE_WORD =
  /^(?:scan|scanned|scanner|img|image|photo|pic|picture|pxl|dsc|dcim|doc|document|docs|file|page|adobe|camscanner|camera|whatsapp|screenshot|download|untitled|new|copy|final|of|at|am|pm|wa|vid|pdf|jpg|jpeg|png|docx|xlsx)$/i;
const LETTERS = /\p{L}{2,}/u;

function words(name: string): string[] {
  return name
    .normalize("NFC")
    .replace(/\.[a-z0-9]{1,5}$/i, "")
    .split(/[\s_.()[\]-]+/)
    .filter(Boolean);
}

function means(word: string): boolean {
  // "scan0012", "WA0007": the machine's word with a number after it.
  return LETTERS.test(word) && !MACHINE_WORD.test(word.replace(/\d+$/, ""));
}

/** True for a title that only a scanner or a phone could have written. */
export function isMachineName(title: string): boolean {
  const parts = words(title);
  return parts.length > 0 && !parts.some(means);
}

/** The title to propose for a file, or "" when its name says too little. */
export function titleFromFile(name: string, max: number): string {
  const parts = words(name);
  if (parts.filter(means).length < 2) return "";
  return parts.join(" ").slice(0, max).trim();
}
