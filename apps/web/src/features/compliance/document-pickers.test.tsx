import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { messages, renderWithIntl } from "@/test/render";
import { me } from "@/test/school-fixtures";
import { ComplianceScreen } from "./ComplianceScreen";
import { PolicyDialog } from "./PoliciesScreen";
import type { Policy } from "./safety-data";

/**
 * The file behind a certificate or a policy (web audit A2, FR-UX-AUD-016, FR-UX-ERR-010): the picker offers
 * every document, and editing keeps a linked one that is not in the list. Synthetic data only.
 */
vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/compliance",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

const DOCS = "GET /bff/api/v1/documents";
let stub: BffStub;

beforeEach(() => {
  stub = installBffStub("staff");
  stub.routes["GET /bff/api/v1/me"] = () =>
    Response.json(me(["compliance.read", "compliance.manage", "document.read"]));
  stub.routes[DOCS] = (_request, url) =>
    url.searchParams.get("cursor") === "p2"
      ? Response.json({ data: [{ id: "d2", title: "Fire NOC 2024" }], next_cursor: null })
      : Response.json({ data: [{ id: "d1", title: "Newest scan" }], next_cursor: "p2" });
});
afterEach(uninstallBffStub);

describe("document pickers", () => {
  it("a certificate's picker offers every document, not the newest page", async () => {
    const counts = { expired: 0, expiring: 0, missing: 0, valid: 0, no_expiry: 0 };
    stub.routes["GET /bff/api/v1/compliance/certificates"] = () =>
      Response.json({
        rows: [],
        counts,
        kinds: [],
        expiring_days: 60,
        verified: false,
        today: "2026-12-02",
        owners: [],
      });
    const user = userEvent.setup();
    renderWithIntl(<ComplianceScreen />);
    await user.click(
      await screen.findByRole("button", { name: messages.en.compliance.recordButton }),
    );
    const dialog = within(await screen.findByRole("dialog"));
    expect(await dialog.findByRole("option", { name: "Fire NOC 2024" })).toBeInTheDocument();
    expect(dialog.getByRole("option", { name: "Newest scan" })).toBeInTheDocument();
    // Never "everything": the PDFs of fee receipts and report cards are documents too, thousands
    // of them, newer than the school's own certificates.
    const purposes = stub.callsTo(DOCS).map((call) => call.url.searchParams.get("purpose"));
    expect(new Set(purposes)).toEqual(new Set(["circular", "policy", "other"]));
  });

  it("says that the list could not be loaded instead of showing no document", async () => {
    stub.routes[DOCS] = () => Response.json({ status: 403, code: "forbidden" }, { status: 403 });
    renderWithIntl(
      <PolicyDialog
        library={{ roles: [], review_months: 12 }}
        policy={null}
        onClose={() => undefined}
      />,
    );
    expect(await screen.findByText(messages.en.common.documentsNotLoaded)).toBeInTheDocument();
  });

  it("editing a policy keeps its linked document when the list does not have it", async () => {
    const policy = {
      id: "p1",
      title: "Child protection policy",
      document: { id: "archived", title: "Child protection (signed)" },
      review_due: "2027-06-01",
      ack_roles: [],
      status: "active",
      version: 1,
    } as unknown as Policy;
    renderWithIntl(
      <PolicyDialog
        library={{ roles: [], review_months: 12 }}
        policy={policy}
        onClose={() => undefined}
      />,
    );
    const picker = await screen.findByRole("combobox", {
      name: new RegExp(messages.en.compliancePolicies.form.document),
    });
    expect(await within(picker).findByRole("option", { name: "Fire NOC 2024" })).toBeTruthy();
    expect(picker).toHaveValue("archived");
    expect(within(picker).getByRole("option", { name: "Child protection (signed)" })).toBeTruthy();
    expect(stub.callsTo(DOCS)[0]?.url.searchParams.get("purpose")).toBe("policy");
  });
});
