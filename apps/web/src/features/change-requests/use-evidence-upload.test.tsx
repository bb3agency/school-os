import { renderHook } from "@testing-library/react";
import type { ApiClient } from "@schoolos/api-client";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { createBffClient } from "@/lib/bff/fetch";
import { installBffStub, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { setStorageSendForTesting } from "./upload";
import { useEvidenceUpload } from "./use-evidence-upload";

/**
 * One signed sheet backs several answers (web audit A2, FR-UX-AUD-017; FR-DPDP-021): the scan is
 * uploaded once, another file gets its own keys, and a file SchoolOS already has is used.
 */
const DOC = "0192f3a4-0000-7000-8000-00000000d0c1";
const UPLOADS = "POST /bff/api/v1/documents/uploads";
const REGISTER = "POST /bff/api/v1/documents";
let stub: BffStub;
let api: ApiClient;

const file = (name: string) =>
  new File(["synthetic"], name, { type: "application/pdf", lastModified: 1 });

beforeEach(() => {
  stub = installBffStub("staff");
  setStorageSendForTesting(() => Promise.resolve(new Response(null, { status: 204 })));
  stub.routes[UPLOADS] = () =>
    Response.json({ upload_id: DOC, url: "https://files.synthetic.test/", fields: {} });
  stub.routes[REGISTER] = () => Response.json({ id: DOC }, { status: 202 });
  api = createBffClient({ kind: "staff", locale: "en" });
});
afterEach(() => {
  setStorageSendForTesting(undefined);
  uninstallBffStub();
});

describe("useEvidenceUpload", () => {
  it("uploads the same scan once for a second answer", async () => {
    const { result } = renderHook(() => useEvidenceUpload(api));
    expect(await result.current.upload(file("scan.pdf"), "Form", () => {})).toBe(DOC);
    expect(await result.current.upload(file("scan.pdf"), "Form", () => {})).toBe(DOC);
    expect(stub.callsTo(UPLOADS)).toHaveLength(1);
  });

  it("uploads it again after an answer was refused because of the form", async () => {
    const { result } = renderHook(() => useEvidenceUpload(api));
    await result.current.upload(file("scan.pdf"), "Form", () => {});
    result.current.forget();
    await result.current.upload(file("scan.pdf"), "Form", () => {});
    expect(stub.callsTo(UPLOADS)).toHaveLength(2);
  });

  it("another file is sent with new keys", async () => {
    const { result } = renderHook(() => useEvidenceUpload(api));
    await result.current.upload(file("scan.pdf"), "Form", () => {});
    await result.current.upload(file("better.pdf"), "Form", () => {});
    const keys = stub.callsTo(UPLOADS).map((call) => call.headers.get("Idempotency-Key"));
    expect(new Set(keys).size).toBe(2);
  });

  it("a file SchoolOS already has is used as it is", async () => {
    const existing = "0192f3a4-0000-7000-8000-00000000d0c2";
    stub.routes[REGISTER] = () =>
      problem(409, "duplicate_document", { existing_document_id: existing });
    const { result } = renderHook(() => useEvidenceUpload(api));
    expect(await result.current.upload(file("scan.pdf"), "Form", () => {})).toBe(existing);
  });

  it("after a refused upload the next try starts with new keys", async () => {
    stub.routes[REGISTER] = () => problem(422, "validation_error");
    const { result } = renderHook(() => useEvidenceUpload(api));
    await expect(result.current.upload(file("scan.pdf"), "Form", () => {})).rejects.toThrow();
    stub.routes[REGISTER] = () => Response.json({ id: DOC }, { status: 202 });
    expect(await result.current.upload(file("scan.pdf"), "Form", () => {})).toBe(DOC);
    const keys = stub.callsTo(REGISTER).map((call) => call.headers.get("Idempotency-Key"));
    expect(new Set(keys).size).toBe(2);
  });
});
