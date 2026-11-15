import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AiDataScreen } from "@/features/admin/AiDataScreen";
import { PolicyTemplatesScreen } from "@/features/compliance/PolicyTemplatesScreen";
import { installBffStub, page, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, messages, renderWithIntl } from "@/test/render";
import { me } from "@/test/school-fixtures";
import type { AiDraft } from "./AiDraftPanel";
import type { Notice } from "./data";
import { NoticeDetailScreen } from "./NoticeDetailScreen";

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/notices",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

const en = messages.en;
const t = en.notices.aiDraft;
const NOTICE = "0192f3a4-0000-7000-8000-00000000a222";
const DOC = "0192f3a4-0000-7000-8000-00000000d222";
const QUOTE = "All schools shall conduct the Annual Sports Meet on 15/12/2026.";

function notice(overrides: Partial<Notice> = {}): Notice {
  return {
    id: NOTICE,
    source: "blank",
    document_id: null,
    status: "draft",
    ai_drafted: false,
    draft_error: null,
    title_en: "",
    body_en: "",
    title_te: "",
    body_te: "",
    created_by: null,
    approved_by: null,
    approved_at: null,
    render_status: null,
    render_error: null,
    files_available: false,
    created_at: "2026-11-15T04:30:00Z",
    updated_at: "2026-11-15T04:30:00Z",
    version: 2,
    ...overrides,
  };
}

const DRAFT: AiDraft = {
  notice_id: NOTICE,
  source: "circular",
  document_id: DOC,
  title_en: "Annual Sports Meet",
  body_en: "Dear parents,\n\nThe Annual Sports Meet is on 15/12/2026.",
  sentences: [
    { text: "Dear parents,", citations: [] },
    {
      text: "The Annual Sports Meet is on 15/12/2026.",
      citations: [{ passage: 2, source: `sos://doc/${DOC}/v1#p1`, page: 1, quote: QUOTE }],
    },
  ],
  passages: [
    { number: 1, page: 1, text: "Office of the District Educational Officer." },
    { number: 2, page: 1, text: QUOTE },
  ],
  whatsapp_title: "Annual Sports Meet at the stadium",
  dropped_sentences: 1,
  model: "gemini-3.5-flash",
  prompt: "parent_notice_cited.v1",
};

let stub: BffStub;
beforeEach(() => {
  stub = installBffStub("staff");
});
afterEach(() => {
  uninstallBffStub();
  expect(intlErrors).toEqual([]);
});

function signedIn(permissions: string[]) {
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(permissions));
}

describe("Draft with AI in the notice editor (FR-KB-108..FR-KB-117; D89)", () => {
  it("drafts from a circular, shows each sentence's source and only fills the editor", async () => {
    signedIn(["notice.draft"]);
    stub.routes[`GET /bff/api/v1/notices/${NOTICE}`] = () => Response.json(notice());
    stub.routes["GET /bff/api/v1/circulars"] = () =>
      page([
        {
          document_id: DOC,
          title: "Annual sports meet",
          issuer: null,
          issued_on: null,
          current_version_no: 1,
          reading_status: "ready",
          reading_error: null,
          reviewed: true,
          open_suggestions: 0,
          tasks: 0,
          created_at: "2026-11-01T04:30:00Z",
        },
      ]);
    stub.routes[`POST /bff/api/v1/notices/${NOTICE}/ai-draft`] = () => Response.json(DRAFT);
    renderWithIntl(<NoticeDetailScreen noticeId={NOTICE} />);
    await userEvent.click(await screen.findByRole("button", { name: t.open }));
    expect(screen.getByText(t.privacy)).toBeVisible();
    await userEvent.click(screen.getByRole("radio", { name: t.fromCircular }));
    const select = await screen.findByLabelText(t.circular);
    await waitFor(() =>
      expect(screen.getByRole("option", { name: "Annual sports meet" })).toBeTruthy(),
    );
    await userEvent.selectOptions(select, DOC);
    await userEvent.click(screen.getByLabelText(t.whatsapp));
    await userEvent.click(screen.getByRole("button", { name: t.write }));
    expect(await screen.findByText("The Annual Sports Meet is on 15/12/2026.")).toBeVisible();
    const call = stub.callsTo(`POST /bff/api/v1/notices/${NOTICE}/ai-draft`)[0];
    expect(JSON.parse(call?.body ?? "{}")).toEqual({
      source: "circular",
      document_id: DOC,
      whatsapp: true,
    });
    // The citation chip opens the passage sentence it came from.
    const chip = screen.getByRole("button", { name: "Show source passage 2" });
    expect(chip).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(chip);
    expect(chip).toHaveAttribute("aria-expanded", "true");
    expect(screen.getAllByText(QUOTE).length).toBeGreaterThan(0);
    expect(screen.getByText(/1 sentence was left out/)).toBeVisible();
    expect(screen.getByText("Annual Sports Meet at the stadium")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: t.use }));
    const title = screen.getByLabelText(en.notices.editor.title) as HTMLInputElement;
    const body = screen.getByLabelText(en.notices.editor.body) as HTMLTextAreaElement;
    expect(title.value).toBe("Annual Sports Meet");
    expect(body.value).toBe(DRAFT.body_en);
    // Invariant 9: nothing was saved; the person saves it.
    expect(stub.callsTo(`PATCH /bff/api/v1/notices/${NOTICE}`)).toHaveLength(0);
    expect(screen.getByText(en.notices.editor.unsaved)).toBeVisible();
  });

  it("refuses a brief with personal numbers before calling the API", async () => {
    signedIn(["notice.draft"]);
    stub.routes[`GET /bff/api/v1/notices/${NOTICE}`] = () => Response.json(notice());
    renderWithIntl(<NoticeDetailScreen noticeId={NOTICE} />);
    await userEvent.click(await screen.findByRole("button", { name: t.open }));
    await userEvent.type(screen.getByLabelText(t.brief), "Call 9876543210 for details.");
    await userEvent.click(screen.getByRole("button", { name: t.write }));
    expect(screen.getByText(t.briefPersonal)).toBeVisible();
    expect(stub.callsTo(`POST /bff/api/v1/notices/${NOTICE}/ai-draft`)).toHaveLength(0);
  });

  it("explains an unsupported draft and a used-up budget", async () => {
    signedIn(["notice.draft"]);
    stub.routes[`GET /bff/api/v1/notices/${NOTICE}`] = () => Response.json(notice());
    let reply = () =>
      problem(422, "validation_error", {
        errors: [{ field: "source", code: "notice_draft_unsupported" }],
      });
    stub.routes[`POST /bff/api/v1/notices/${NOTICE}/ai-draft`] = () => reply();
    renderWithIntl(<NoticeDetailScreen noticeId={NOTICE} />);
    await userEvent.click(await screen.findByRole("button", { name: t.open }));
    await userEvent.type(screen.getByLabelText(t.brief), "Sports day is on 14/11/2026.");
    await userEvent.click(screen.getByRole("button", { name: t.write }));
    expect(await screen.findByText(t.errors.notice_draft_unsupported.title)).toBeVisible();
    reply = () => problem(429, "ai_budget_exhausted");
    await userEvent.click(screen.getByRole("button", { name: t.write }));
    expect(await screen.findByText(en.notices.errors.ai_budget_exhausted.title)).toBeVisible();
  });
});

describe("AI data handling page and the AI use policy template (FR-KB-118..FR-KB-125)", () => {
  it("shows the facts and says not confirmed while zero data retention is not confirmed", async () => {
    signedIn(["kb.ask"]);
    stub.routes["GET /bff/api/v1/knowledge/data-handling"] = () =>
      Response.json({
        provider: "Google Gemini on Vertex AI (Google Cloud)",
        provider_key: "gemini",
        model_region: "asia-south1",
        model_region_label: "Mumbai, India",
        region_in_india: true,
        zero_data_retention: "not_confirmed",
        zero_data_retention_text: "Not confirmed. Zero data retention has not been confirmed.",
        offline: false,
        offline_note: null,
        school_ai_enabled: true,
        features: [
          { key: "ask", title: "Ask the school", sends: ["Your question."], never: ["Records."] },
        ],
        always: ["A person checks every draft."],
        retention: ["Deleted after 180 days."],
        query_retention_days: 180,
        config_version: 1,
      });
    renderWithIntl(<AiDataScreen />);
    expect(await screen.findByText("Mumbai, India")).toBeVisible();
    expect(screen.getByText(en.aiData.zdrNotConfirmed)).toBeVisible();
    expect(screen.queryByText(en.aiData.zdrConfirmed)).toBeNull();
    expect(screen.getByText("Deleted after 180 days.")).toBeVisible();
  });

  it("prints the AI use policy template filled with facts", async () => {
    signedIn(["compliance.read"]);
    stub.routes["GET /bff/api/v1/compliance/policy-templates"] = () =>
      Response.json({
        items: [
          {
            key: "ai_use_by_staff",
            version: 1,
            title: "Use of AI tools by staff",
            summary: "How staff may use AI.",
            suggested_roles: ["teacher"],
            sections: [{ heading: "Purpose", text: "This policy says how staff of X use AI." }],
            school_name: "Synthetic Vidyalaya",
          },
        ],
      });
    renderWithIntl(<PolicyTemplatesScreen />);
    expect(await screen.findByRole("heading", { name: "Use of AI tools by staff" })).toBeVisible();
    expect(screen.getByText("Template version 1")).toBeVisible();
    expect(screen.getByRole("button", { name: en.policyTemplates.print })).toBeVisible();
  });
});
