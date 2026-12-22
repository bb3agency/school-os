import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { me } from "@/test/records-fixtures";
import {
  ASK_ROUTE,
  CHAT,
  detailRoute,
  message,
  renderChat,
  sse,
  sseResponse,
  summary,
} from "./chat-test-utils";

const nav = vi.hoisted(() => ({
  path: "/ask/c/x",
  params: { locale: "en" } as Record<string, string>,
}));

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => nav.path,
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => nav.params,
  };
});

let stub: BffStub;

beforeEach(() => {
  nav.path = `/ask/c/${CHAT.conversation}`;
  nav.params = { locale: "en", conversationId: CHAT.conversation };
  stub = installBffStub("staff");
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["kb.ask", "document.read"]));
  stub.routes[detailRoute(CHAT.conversation)] = () =>
    Response.json({ ...summary(), messages: [message()] });
});

afterEach(() => uninstallBffStub());

const body = (index: number) =>
  JSON.parse(stub.callsTo(ASK_ROUTE)[index]?.body ?? "{}") as Record<string, unknown>;

const answer = () =>
  sseResponse([
    sse("meta", {
      query_id: CHAT.query2,
      language: "en",
      mode: "full",
      conversation_id: CHAT.conversation,
      title: "Exam dates",
    }),
    sse("final", { text: "Class 7 exams begin at 10. [1]", status: "answered", mode: "full" }),
    sse("citation", {
      index: 1,
      source: "sos://doc/0192f3a4-0000-7000-8000-00000000c701/v2#p1",
      title: "Circular",
      snippet: "x",
    }),
    sse("done", { latency_ms: 900, cited_sources: 1, status: "answered", mode: "full" }),
  ]);

describe("Ask, the second try", () => {
  it("FR-DDA-263: Try again after a failed edit still replaces the question, and empties the box", async () => {
    let n = 0;
    stub.routes[ASK_ROUTE] = () => (n++ === 0 ? problem(503, "ai_unavailable") : answer());
    renderChat();
    const user = userEvent.setup();
    await screen.findByText("Exams begin on 22/09/2026.");
    await user.click(screen.getByRole("button", { name: "Edit question" }));
    const box = screen.getByLabelText("Edit your question");
    await user.clear(box);
    await user.type(box, "When do Class 7 exams begin?");
    await user.click(screen.getByRole("button", { name: "Send" }));
    await user.click(await screen.findByRole("button", { name: "Try again" }));
    await waitFor(() => expect(stub.callsTo(ASK_ROUTE)).toHaveLength(2));
    expect(body(1)).toEqual({
      question: "When do Class 7 exams begin?",
      conversation_id: CHAT.conversation,
      edit_of: CHAT.query,
    });
    const log = screen.getByRole("log");
    await within(log).findByText("Class 7 exams begin at 10.");
    expect(within(log).getAllByRole("article")).toHaveLength(1);
    expect(screen.getByLabelText(/^Your question/)).toHaveValue("");
  });

  it("FR-DDA-263: Try again after a failed 'ask again' asks again, not a second question", async () => {
    let n = 0;
    stub.routes[ASK_ROUTE] = () => (n++ === 0 ? problem(503, "ai_unavailable") : answer());
    renderChat();
    const user = userEvent.setup();
    await screen.findByText("Exams begin on 22/09/2026.");
    await user.click(screen.getByRole("button", { name: "Ask again for a new answer" }));
    await user.click(await screen.findByRole("button", { name: "Try again" }));
    await waitFor(() => expect(stub.callsTo(ASK_ROUTE)).toHaveLength(2));
    expect(body(1).regenerate_of).toBe(CHAT.query);
  });

  it("FR-DDA-264: 'Not helpful' after 'Yes, helpful' asks why and is sent, and stays chosen", async () => {
    const sent: unknown[] = [];
    stub.routes[`POST /bff/api/v1/knowledge/queries/${CHAT.query}/feedback`] = () =>
      Response.json({
        query_id: CHAT.query,
        feedback: "helpful",
        reason: null,
        recorded_at: "2026-09-28T05:00:00Z",
      });
    renderChat();
    const user = userEvent.setup();
    await screen.findByText("Exams begin on 22/09/2026.");
    await user.click(screen.getByRole("button", { name: "Yes, helpful" }));
    await screen.findByText(/Thank you/);
    await user.click(screen.getByRole("button", { name: "No, not helpful" }));
    const send = await screen.findByRole("button", { name: "Send feedback" });
    await user.click(send);
    await screen.findByText(/Thank you/);
    for (const call of stub.callsTo(`POST /bff/api/v1/knowledge/queries/${CHAT.query}/feedback`)) {
      sent.push(JSON.parse(call.body ?? "{}"));
    }
    expect(sent).toEqual([{ feedback: "helpful" }, { feedback: "not_helpful" }]);
  });
});
