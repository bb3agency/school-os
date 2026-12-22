/**
 * What ids, codes and numbers look like (the API's Pydantic patterns). Apart from
 * `lib/validation`, so a screen that only checks an id does not load zod (FR-SHW-061).
 */

/** Same pattern as the API's `Gstin` (state code 2 digits, PAN, entity, Z, check char). */
export const GSTIN_PATTERN = /^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/;
export const PAN_PATTERN = /^[A-Z]{5}[0-9]{4}[A-Z]$/;
export const EMAIL_PATTERN = /^[^@\s]{1,64}@[a-z0-9.-]+\.[a-z]{2,63}$/;
export const DOMAIN_PATTERN = /^([a-z0-9-]{1,63}\.)+[a-z]{2,63}$/;
export const TENANT_CODE_PATTERN = /^[a-z][a-z0-9-]{1,31}$/;
export const PLAN_CODE_PATTERN = /^[a-z0-9][a-z0-9-]{1,40}$/;
export const FLAG_KEY_PATTERN = /^[a-z0-9_]+(\.[a-z0-9_]+)+$/;
export const VERSION_PATTERN = /^[0-9A-Za-z][0-9A-Za-z.+-]{0,39}$/;
export const HOST_REF_PATTERN = /^i-[0-9a-f]{8,17}$/;
export const PAYMENT_REFERENCE_PATTERN = /^[A-Za-z0-9/_.-]{1,64}$/;
export const MONEY_PATTERN = /^\d{1,12}(\.\d{1,2})?$/;
export const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
