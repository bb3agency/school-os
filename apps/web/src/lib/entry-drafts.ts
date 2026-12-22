import { DEVICE_DRAFT_PREFIX, deviceDraftKeys, draftStorage } from "@/lib/device-drafts";
import { anything, fields, finite, oneOf, shape, text, type Shape } from "@/lib/shape";

/**
 * Unsaved entry drafts kept in the browser on shared office PCs (ADR-0078, lead decision D95;
 * FR-MRK-061, FR-ATT-084..FR-ATT-086).
 *
 * A grid that a person types into (marks today) keeps what they typed on this device so a
 * closed tab, a crash or a dropped connection does not lose it. The rules:
 * - a draft holds ids and codes only (student ids, marks numbers, "AB", a subject code or
 *   name, the maximum marks): never a student's name, admission number or any other personal
 *   data. Each screen passes a schema (`lib/shape` or zod) that refuses anything else;
 * - one key per screen, school, member and scope (`sos.draft.entry.<screen>.<tenant>.<member>.
 *   <scope>`), so two people on one PC never see each other's drafts;
 * - kept for `ENTRY_DRAFT_KEEP_HOURS` (12 h), then removed unread;
 * - every draft of another school or member is removed unread when an entry screen opens
 *   (a session or member change), and every draft under `sos.draft.` goes on sign-out, Lock
 *   now, the idle timeout and on the signed-out page (`lib/device-drafts`);
 * - a draft is never sent on its own: the screen offers "Restore" or "Discard" first;
 * - storage may be missing or throw (private window, blocked or full site data): every access
 *   is wrapped and the screen then just keeps the entries for this page.
 */

export const ENTRY_DRAFT_KEEP_HOURS = 12;
const HOUR_MS = 3_600_000;
export const ENTRY_DRAFT_PREFIX = `${DEVICE_DRAFT_PREFIX}entry.`;

/** Key segments: ids and short codes only (UUIDs, "marks"), never free text. */
const SEGMENT = /^[A-Za-z0-9_-]{1,64}$/;

export interface DraftOwner {
  /** The active school (GET /me `tenant_id`). */
  tenant: string;
  /** The signed-in membership (GET /me `membership_id`), never a name. */
  member: string;
}

interface Envelope {
  v: 1;
  screen: string;
  tenant: string;
  member: string;
  scope: string;
  saved_at: number;
  keep_until: number;
  data: unknown;
}

const segment = text(SEGMENT);
export const envelopeShape = shape<Envelope>(
  fields<Envelope>({
    v: oneOf(1),
    screen: segment,
    tenant: segment,
    member: segment,
    scope: text(undefined, 200),
    saved_at: finite,
    keep_until: finite,
    data: anything,
  }),
);

export interface EntryDraft<T> {
  savedAt: number;
  data: T;
}

function segmentsOk(...parts: string[]): boolean {
  return parts.every((part) => SEGMENT.test(part));
}

/** `scope` is one or more id segments joined by "." (e.g. section id and exam id). */
export function entryDraftKey(screen: string, owner: DraftOwner, scope: readonly string[]): string {
  return `${ENTRY_DRAFT_PREFIX}${screen}.${owner.tenant}.${owner.member}.${scope.join(".")}`;
}

function validKey(screen: string, owner: DraftOwner, scope: readonly string[]): string | null {
  if (!segmentsOk(screen, owner.tenant, owner.member, ...scope) || scope.length === 0) return null;
  return entryDraftKey(screen, owner, scope);
}

function remove(store: Storage | null, key: string): void {
  try {
    store?.removeItem(key);
  } catch {
    // Nothing to remove from blocked storage.
  }
}

function readEnvelope(store: Storage | null, key: string): Envelope | null {
  let raw: string | null = null;
  try {
    raw = store?.getItem(key) ?? null;
  } catch {
    return null;
  }
  if (raw === null) return null;
  try {
    const parsed = envelopeShape.safeParse(JSON.parse(raw));
    return parsed.success ? parsed.data : null;
  } catch {
    return null;
  }
}

/**
 * Remove every entry draft that is expired, unreadable, or belongs to another school or member
 * (removed unread: a shared office PC keeps nothing of the previous person).
 */
export function sweepEntryDrafts(owner: DraftOwner, now: number = Date.now()): void {
  const store = draftStorage();
  for (const key of deviceDraftKeys(store)) {
    if (!key.startsWith(ENTRY_DRAFT_PREFIX)) continue;
    const envelope = readEnvelope(store, key);
    if (
      !envelope ||
      envelope.keep_until <= now ||
      envelope.tenant !== owner.tenant ||
      envelope.member !== owner.member ||
      key !== entryDraftKey(envelope.screen, owner, envelope.scope.split("."))
    ) {
      remove(store, key);
    }
  }
}

/** This person's draft for one screen and scope, or null (also when the shape is refused). */
export function readEntryDraft<T>(
  screen: string,
  owner: DraftOwner,
  scope: readonly string[],
  schema: Shape<T>,
  now: number = Date.now(),
): EntryDraft<T> | null {
  sweepEntryDrafts(owner, now);
  const key = validKey(screen, owner, scope);
  if (!key) return null;
  const store = draftStorage();
  const envelope = readEnvelope(store, key);
  if (!envelope) return null;
  const data = schema.safeParse(envelope.data);
  if (!data.success) {
    remove(store, key);
    return null;
  }
  return { savedAt: envelope.saved_at, data: data.data };
}

/** The scopes (newest first) this person has a kept draft for on `screen` (FR-PHN-007). */
export function listEntryDrafts(
  screen: string,
  owner: DraftOwner,
  now: number = Date.now(),
): Array<{ scope: string[]; savedAt: number }> {
  sweepEntryDrafts(owner, now);
  const store = draftStorage();
  return deviceDraftKeys(store)
    .filter((key) => key.startsWith(ENTRY_DRAFT_PREFIX))
    .map((key) => readEnvelope(store, key))
    .filter((envelope): envelope is Envelope => envelope?.screen === screen)
    .map((envelope) => ({ scope: envelope.scope.split("."), savedAt: envelope.saved_at }))
    .sort((a, b) => b.savedAt - a.savedAt);
}

/**
 * Keep (or replace) the draft. False when it cannot be kept: the device refuses (blocked or
 * full storage) or the data does not pass the screen's schema (nothing is written then).
 */
export function writeEntryDraft<T>(
  screen: string,
  owner: DraftOwner,
  scope: readonly string[],
  data: T,
  schema: Shape<T>,
  now: number = Date.now(),
): boolean {
  const key = validKey(screen, owner, scope);
  const store = draftStorage();
  if (!key || !store) return false;
  const parsed = schema.safeParse(data);
  if (!parsed.success) return false;
  const envelope: Envelope = {
    v: 1,
    screen,
    tenant: owner.tenant,
    member: owner.member,
    scope: scope.join("."),
    saved_at: now,
    keep_until: now + ENTRY_DRAFT_KEEP_HOURS * HOUR_MS,
    data: parsed.data,
  };
  try {
    store.setItem(key, JSON.stringify(envelope));
    return true;
  } catch {
    return false;
  }
}

export function clearEntryDraft(screen: string, owner: DraftOwner, scope: readonly string[]): void {
  const key = validKey(screen, owner, scope);
  if (key) remove(draftStorage(), key);
}
