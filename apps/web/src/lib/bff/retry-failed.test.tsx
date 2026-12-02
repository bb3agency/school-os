import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ReceiptDetailScreen } from "@/features/fees/ReceiptDetailScreen";
import { ImportDetailScreen } from "@/features/imports/ImportDetail";
import { StudentsScreen } from "@/features/students/StudentList";
import { installBffStub, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { messages, renderWithIntl } from "@/test/render";
import { me } from "@/test/school-fixtures";

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

const ID = "0192f3a4-0000-7000-8000-00000000f201";
const tc = messages.en.common;
let stub: BffStub;
beforeEach(() => {
  stub = installBffStub("staff");
  stub.routes["GET /bff/api/v1/me"] = () =>
    Response.json(me(["student.read_basic", "import.run", "fee.collect"]));
});
afterEach(uninstallBffStub);

/**
 * FR-UX-OFF-030: "We couldn't load this information" after a dropped connection has a way
 * forward on the page itself ("Try again"); it had none on the lists and record pages here.
 */
describe("a failed load can be tried again", () => {
  it.each([
    ["the student list", () => <StudentsScreen />, "POST /bff/api/v1/students/search"],
    ["an import", () => <ImportDetailScreen importId={ID} />, `GET /bff/api/v1/imports/${ID}`],
    [
      "a fee receipt",
      () => <ReceiptDetailScreen receiptId={ID} />,
      `GET /bff/api/v1/fees/receipts/${ID}`,
    ],
  ])("%s", async (_name, view, route) => {
    stub.routes[route] = () => problem(502, "bad_gateway");
    const user = userEvent.setup();
    renderWithIntl(view());
    await screen.findByText(tc.loadErrorTitle);
    const before = stub.callsTo(route).length;
    stub.routes[route] = () => problem(404, "not_found");
    await user.click(screen.getByRole("button", { name: tc.retry }));
    await vi.waitFor(() => expect(stub.callsTo(route).length).toBeGreaterThan(before));
    // "Not found" is an answer: asking again would not change it.
    await vi.waitFor(() => expect(screen.queryByRole("button", { name: tc.retry })).toBeNull());
  });
});
