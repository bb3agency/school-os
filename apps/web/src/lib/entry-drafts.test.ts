import { afterEach, describe, expect, it, vi } from "vitest";
import { chooseSchool, forgetSessionInfo, signOut } from "@/lib/bff/session-client";
import { clearDeviceDrafts, deviceDraftKeys, draftStorage } from "@/lib/device-drafts";
import * as z from "@/lib/zod";
import {
  ENTRY_DRAFT_KEEP_HOURS,
  clearEntryDraft,
  entryDraftKey,
  readEntryDraft,
  sweepEntryDrafts,
  writeEntryDraft,
} from "./entry-drafts";

// ADR-0078, lead decision D95 (FR-MRK-061, FR-ATT-084..FR-ATT-086).

const TENANT = "0192f3a4-0000-7000-8000-000000000001";
const ME = { tenant: TENANT, member: "0192f3a4-0000-7000-8000-0000000000b1" };
const OTHER_MEMBER = { tenant: TENANT, member: "0192f3a4-0000-7000-8000-0000000000b2" };
const OTHER_SCHOOL = { tenant: "0192f3a4-0000-7000-8000-000000000002", member: ME.member };
const SCOPE = ["0192f3a4-0000-7000-8000-00000000e001", "0192f3a4-0000-7000-8000-00000000ea01"];
const STUDENT = "0192f3a4-0000-7000-8000-00000000e501";
const HOUR = 3_600_000;
const NOW = Date.UTC(2026, 10, 17, 5, 12);

const schema = z.object({
  values: z.record(z.string().regex(/^[A-Za-z0-9-]{1,64}$/), z.string().regex(/^(?:AB|\d{1,4})$/)),
});
type Data = z.infer<typeof schema>;
const data: Data = { values: { [STUDENT]: "42" } };

afterEach(() => {
  clearDeviceDrafts();
  vi.restoreAllMocks();
});

describe("entry drafts kept in the browser (ADR-0078)", () => {
  it("saves and restores a draft per school, member and scope", () => {
    expect(writeEntryDraft("marks", ME, SCOPE, data, schema, NOW)).toBe(true);
    expect(deviceDraftKeys()).toEqual([entryDraftKey("marks", ME, SCOPE)]);
    expect(entryDraftKey("marks", ME, SCOPE)).toBe(
      `sos.draft.entry.marks.${TENANT}.${ME.member}.${SCOPE.join(".")}`,
    );
    expect(readEntryDraft("marks", ME, SCOPE, schema, NOW + HOUR)).toEqual({
      savedAt: NOW,
      data,
    });
    // Another scope reads nothing.
    expect(readEntryDraft("marks", ME, [SCOPE[0] ?? "", "other"], schema, NOW)).toBeNull();
  });

  it("expires after the keep time and is then removed unread", () => {
    writeEntryDraft("marks", ME, SCOPE, data, schema, NOW);
    const late = NOW + ENTRY_DRAFT_KEEP_HOURS * HOUR;
    expect(ENTRY_DRAFT_KEEP_HOURS).toBe(12);
    expect(readEntryDraft("marks", ME, SCOPE, schema, late - 1)).not.toBeNull();
    expect(readEntryDraft("marks", ME, SCOPE, schema, late)).toBeNull();
    expect(deviceDraftKeys()).toEqual([]);
  });

  it("removes another member's or another school's drafts unread (session change)", () => {
    writeEntryDraft("marks", OTHER_MEMBER, SCOPE, data, schema, NOW);
    writeEntryDraft("marks", OTHER_SCHOOL, SCOPE, data, schema, NOW);
    writeEntryDraft("marks", ME, SCOPE, data, schema, NOW);
    expect(deviceDraftKeys()).toHaveLength(3);
    sweepEntryDrafts(ME, NOW);
    expect(deviceDraftKeys()).toEqual([entryDraftKey("marks", ME, SCOPE)]);
    expect(readEntryDraft("marks", OTHER_MEMBER, SCOPE, schema, NOW)).toBeNull();
  });

  it("is cleared with every other device draft on sign-out", () => {
    writeEntryDraft("marks", ME, SCOPE, data, schema, NOW);
    draftStorage()?.setItem("sos.ui.sidebar", "collapsed");
    clearDeviceDrafts();
    expect(deviceDraftKeys()).toEqual([]);
    expect(draftStorage()?.getItem("sos.ui.sidebar")).toBe("collapsed");
    draftStorage()?.removeItem("sos.ui.sidebar");
  });

  it("goes with the session: sign-out and a school switch clear it (FR-ATT-082)", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.startsWith("/bff/auth/session")) {
          return Response.json({ authenticated: true, csrf_token: "csrf" });
        }
        if (url.startsWith("/bff/auth/logout"))
          return Response.json({ redirect_to: "/signed-out" });
        return new Response(null, { status: 204 });
      }),
    );
    try {
      writeEntryDraft("marks", ME, SCOPE, data, schema, NOW);
      const navigate = vi.fn();
      await signOut("staff", navigate);
      expect(navigate).toHaveBeenCalledWith("/signed-out");
      expect(deviceDraftKeys()).toEqual([]);

      writeEntryDraft("marks", ME, SCOPE, data, schema, NOW);
      expect(await chooseSchool(OTHER_SCHOOL.tenant)).toBeNull();
      expect(deviceDraftKeys()).toEqual([]);
    } finally {
      forgetSessionInfo();
      vi.unstubAllGlobals();
    }
  });

  it("stores ids and codes only: a name in the data is refused and nothing is written", () => {
    const named = { values: { [STUDENT]: "Synthetica Ravi" } } as Data;
    expect(writeEntryDraft("marks", ME, SCOPE, named, schema, NOW)).toBe(false);
    expect(deviceDraftKeys()).toEqual([]);
    writeEntryDraft("marks", ME, SCOPE, data, schema, NOW);
    const raw = draftStorage()?.getItem(entryDraftKey("marks", ME, SCOPE)) ?? "";
    expect(raw).not.toMatch(/Synthetica|Ravi/);
    expect(Object.keys(JSON.parse(raw) as object).sort()).toEqual(
      ["data", "keep_until", "member", "saved_at", "scope", "screen", "tenant", "v"].sort(),
    );
  });

  it("refuses free text in key segments", () => {
    const bad = { tenant: TENANT, member: "Synthetica Ravi" };
    expect(writeEntryDraft("marks", bad, SCOPE, data, schema, NOW)).toBe(false);
    expect(deviceDraftKeys()).toEqual([]);
  });

  it("drops a stored draft whose shape the screen no longer accepts", () => {
    draftStorage()?.setItem(
      entryDraftKey("marks", ME, SCOPE),
      JSON.stringify({
        v: 1,
        screen: "marks",
        tenant: ME.tenant,
        member: ME.member,
        scope: SCOPE.join("."),
        saved_at: NOW,
        keep_until: NOW + HOUR,
        data: { values: { [STUDENT]: "Synthetica Ravi" } },
      }),
    );
    expect(readEntryDraft("marks", ME, SCOPE, schema, NOW)).toBeNull();
    expect(deviceDraftKeys()).toEqual([]);
  });

  it("survives blocked storage: every access is wrapped", () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("quota", "QuotaExceededError");
    });
    expect(writeEntryDraft("marks", ME, SCOPE, data, schema, NOW)).toBe(false);
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new DOMException("blocked", "SecurityError");
    });
    expect(readEntryDraft("marks", ME, SCOPE, schema, NOW)).toBeNull();
    expect(() => clearEntryDraft("marks", ME, SCOPE)).not.toThrow();
  });
});
