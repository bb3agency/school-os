/** 10–13 digits, optionally with +, spaces or hyphens (the API allows 6–20 characters). */
export function validPhone(value: string): boolean {
  if (!/^\+?[0-9][0-9 -]*$/.test(value)) return false;
  const digits = value.replace(/\D/g, "").length;
  return digits >= 10 && digits <= 13 && value.length <= 20;
}
