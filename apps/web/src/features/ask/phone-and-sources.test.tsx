import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, renderWithIntl } from "@/test/render";
import { me } from "@/test/school-fixtures";
import { SourceCard } from "./Citations";
import { ConversationMenu } from "./ConversationMenu";

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/ask",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

let stub: BffStub;
beforeEach(() => {
  stub = installBffStub("staff");
});
afterEach(() => {
  uninstallBffStub();
  expect(intlErrors).toEqual([]);
});

const DOC = "0192f3a4-0000-7000-8000-00000000d0c1";

describe("Ask on a phone and its sources (FR-UI-098)", () => {
  it("the other Ask pages this person may open are in the chat's options", async () => {
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["kb.ask", "document.read"]));
    renderWithIntl(<ConversationMenu conversation={null} />);
    await userEvent.click(screen.getByRole("button", { name: "Chat options" }));
    expect(await screen.findByRole("link", { name: "Search documents" })).toHaveAttribute(
      "href",
      "/ask/search",
    );
    expect(screen.getByRole("link", { name: "Verified answers" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Unanswered questions" })).toBeNull();
    expect(screen.getByRole("link", { name: "All chats" })).toBeInTheDocument();
  });

  it("a source gives its whole quote to a reader, its page and the cited version", () => {
    const words = "The school reopens on 13/10/2026 after the Dasara holidays. ".repeat(6).trim();
    renderWithIntl(
      <ol>
        <SourceCard
          id="s-1"
          citation={{
            index: 1,
            source: `sos://doc/${DOC}/v2#p3`,
            title: "Holiday circular",
            snippet: words,
            withheld: false,
          }}
        />
      </ol>,
    );
    const card = screen.getByRole("listitem");
    expect(within(card).getByText(words)).toBeInTheDocument();
    expect(within(card).getByRole("link", { name: /^Holiday circular/ })).toBeInTheDocument();
    expect(within(card).getByRole("button", { name: /Download version 2/ })).toBeInTheDocument();
  });
});
