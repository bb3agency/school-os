import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { installBffStub, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, renderWithIntl } from "@/test/render";
import { me } from "@/test/school-fixtures";
import type { Batch } from "./data";
import { CardLinkButton, ParentSharePanel } from "./ShareWithParents";
import type { BatchShare, CardShare, LinkSettings, MessagesPreview } from "./share-data";

// Synthetic fixtures only (invented names). FR-PUB-023..FR-PUB-026.
const id = (suffix: string) => `0192f3a4-0000-7000-8000-${suffix.padStart(12, "0")}`;
const SEC = { id: id("s9"), class_id: id("c9"), academic_year_id: id("y1"), label: "IX-A" };
const CARD_ID = id("k1");
const GUARDIAN = id("g1");
const BATCH: Batch = {
  id: id("b1"),
  academic_year_id: SEC.academic_year_id,
  section: SEC,
  period: "T1",
  period_name: "Term 1",
  scheme_key: "bseap-cce",
  scheme_version: 1,
  status: "approved",
  generation: 1,
  print_rank: false,
  generated_at: "2026-10-01T05:00:00Z",
  approved_at: "2026-10-02T05:00:00Z",
  cards: 30,
  pdfs_ready: 30,
  outdated: false,
  version: 2,
  items: [],
};
const ON: LinkSettings = { enabled: true, link_days: 30, version: 3 };
const SHARE: BatchShare = {
  batch_id: BATCH.id,
  status: "approved",
  enabled: true,
  shareable: true,
  blocked_reason: null,
  cards: 30,
  cards_with_link: 12,
  cards_viewed: 5,
  link_days: 30,
};
const PREVIEW: MessagesPreview = {
  preview_token: "rc_" + "a".repeat(40),
  cards: 30,
  students: 28,
  guardians: 40,
  recipients: 41,
  skipped_students: { no_guardian: 2 },
  skipped_guardians: { no_optin: 6, already_sent: 3 },
  estimated_cost_inr: "5.58",
  utility_rate_inr: "0.115",
  gst_percent: "18",
  blocked_reason: null,
};
const CARD: CardShare = {
  card_id: CARD_ID,
  shareable: true,
  blocked_reason: null,
  guardians: [
    {
      guardian_id: GUARDIAN,
      full_name: "Venkata Ramana Synthetic Kommineni",
      relationship: "father",
      is_primary: true,
    },
  ],
  has_link: false,
  viewed: false,
  link_days: 30,
};

let stub: BffStub;

beforeEach(() => {
  stub = installBffStub("staff");
});
afterEach(() => {
  uninstallBffStub();
  expect(intlErrors).toEqual([]);
});

function school(permissions: string[], settings: LinkSettings = ON, share: BatchShare = SHARE) {
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(permissions));
  stub.routes["GET /bff/api/v1/report-cards/settings/parent-links"] = () => Response.json(settings);
  stub.routes[`GET /bff/api/v1/report-card-batches/${BATCH.id}/parent-links`] = () =>
    Response.json(share);
}

describe("share approved report cards with parents (FR-PUB-023..FR-PUB-026)", () => {
  it("shows counts only and the principal's switch", async () => {
    school(["report_card.share", "report_card.approve"]);
    stub.routes["PUT /bff/api/v1/report-cards/settings/parent-links"] = () =>
      Response.json({ ...ON, enabled: false, version: 4 });
    renderWithIntl(<ParentSharePanel batch={BATCH} />);
    expect(
      await screen.findByText("12 cards have a parent link out of 30. 5 were opened."),
    ).toBeInTheDocument();
    const toggle = screen.getByRole("switch", { name: "Let parents open approved report cards" });
    expect(toggle).toHaveAttribute("aria-checked", "true");
    await userEvent.setup().click(toggle);
    await waitFor(() =>
      expect(stub.callsTo("PUT /bff/api/v1/report-cards/settings/parent-links")).toHaveLength(1),
    );
    const [call] = stub.callsTo("PUT /bff/api/v1/report-cards/settings/parent-links");
    expect(call?.headers.get("if-match")).toBe('W/"3"');
    expect(JSON.parse(String(call?.body))).toEqual({ enabled: false });
  });

  it("explains when links are off and offers no send to the office", async () => {
    school(
      ["report_card.share"],
      { ...ON, enabled: false },
      {
        ...SHARE,
        enabled: false,
        shareable: false,
        blocked_reason: "links_off",
      },
    );
    renderWithIntl(<ParentSharePanel batch={BATCH} />);
    expect(await screen.findByText("Report card links are off")).toBeInTheDocument();
    expect(
      screen.getByText("Report card links for parents are off. Ask the principal to turn them on."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("switch")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Send on WhatsApp" })).not.toBeInTheDocument();
    // FR-RC-051 (T2-1): the switch lives only in this panel, not in report card settings.
    expect(
      screen.getByText(
        "The principal can turn on report card links for parents with the switch under Share with parents.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText(/report card settings/i)).toBeNull();
  });

  it("previews who gets a message and sends with an Idempotency-Key", async () => {
    school(["report_card.share"]);
    stub.routes[`POST /bff/api/v1/report-card-batches/${BATCH.id}/parent-messages/preview`] = () =>
      Response.json(PREVIEW);
    stub.routes[`POST /bff/api/v1/report-card-batches/${BATCH.id}/parent-messages`] = () =>
      Response.json(
        { students: 28, recipients: 41, queued: 41, skipped_students: {}, skipped_guardians: {} },
        { status: 202 },
      );
    renderWithIntl(<ParentSharePanel batch={BATCH} />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Send on WhatsApp" }));
    const dialog = await screen.findByRole("dialog", { name: "Send report cards to parents" });
    expect(await within(dialog).findByText("₹5.58")).toBeInTheDocument();
    expect(within(dialog).getByText("Already got this report card")).toBeInTheDocument();
    expect(within(dialog).getByText("2 students have no guardian on record.")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Send 41 messages" }));
    expect(await screen.findByText("41 messages are queued.")).toBeInTheDocument();
    const [call] = stub.callsTo(`POST /bff/api/v1/report-card-batches/${BATCH.id}/parent-messages`);
    expect(call?.headers.get("idempotency-key")).toBeTruthy();
    expect(JSON.parse(String(call?.body))).toEqual({ preview_token: PREVIEW.preview_token });
  });

  it("keeps Send disabled when the preview is blocked", async () => {
    school(["report_card.share"]);
    stub.routes[`POST /bff/api/v1/report-card-batches/${BATCH.id}/parent-messages/preview`] = () =>
      Response.json({ ...PREVIEW, blocked_reason: "template_not_approved" });
    renderWithIntl(<ParentSharePanel batch={BATCH} />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Send on WhatsApp" }));
    const dialog = await screen.findByRole("dialog", { name: "Send report cards to parents" });
    expect(await within(dialog).findByText("Nothing can be sent now")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Send 41 messages" })).toBeDisabled();
  });

  it("makes one guardian's link to copy, and says why when it is refused", async () => {
    school(["report_card.share"]);
    stub.routes[`GET /bff/api/v1/report-cards/${CARD_ID}/parent-links`] = () => Response.json(CARD);
    let calls = 0;
    stub.routes[`POST /bff/api/v1/report-cards/${CARD_ID}/parent-links`] = () => {
      calls += 1;
      return calls === 1
        ? Response.json(
            { url: "https://p.example.test/p/synthetic-token", expires_at: "2026-12-15T05:00:00Z" },
            { status: 201 },
          )
        : problem(409, "links_off");
    };
    renderWithIntl(<CardLinkButton cardId={CARD_ID} studentName="Asha Synthetic" />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Parent link" }));
    const dialog = await screen.findByRole("dialog", { name: "Parent link for this report card" });
    expect(await within(dialog).findByText("No parent has a link to this card yet.")).toBeVisible();
    await user.click(
      within(dialog).getByRole("button", {
        name: "Make link for Venkata Ramana Synthetic Kommineni",
      }),
    );
    expect(await within(dialog).findByRole("textbox", { name: "Link (shown once)" })).toHaveValue(
      "https://p.example.test/p/synthetic-token",
    );
    const [call] = stub.callsTo(`POST /bff/api/v1/report-cards/${CARD_ID}/parent-links`);
    expect(JSON.parse(String(call?.body))).toEqual({ guardian_id: GUARDIAN });
    await user.click(
      within(dialog).getByRole("button", {
        name: "Make link for Venkata Ramana Synthetic Kommineni",
      }),
    );
    expect(await within(dialog).findByText("Report card links are off")).toBeInTheDocument();
  });

  it("renders nothing without a sharing or approving permission", async () => {
    school(["report_card.read"]);
    const { container } = renderWithIntl(<ParentSharePanel batch={BATCH} />);
    await waitFor(() => expect(stub.callsTo("GET /bff/api/v1/me")).not.toHaveLength(0));
    expect(container).toBeEmptyDOMElement();
    expect(
      stub.callsTo(`GET /bff/api/v1/report-card-batches/${BATCH.id}/parent-links`),
    ).toHaveLength(0);
  });
});
