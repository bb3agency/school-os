import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { installBffStub, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { messages, renderWithIntl } from "@/test/render";
import { me } from "@/test/school-fixtures";
import { NewExamCard } from "./NewExamCard";

const en = messages.en.marks.newExam;
const ROUTE = "POST /bff/api/v1/exams";

let stub: BffStub;

beforeEach(() => {
  stub = installBffStub("staff");
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["exam.manage"]));
});

afterEach(() => uninstallBffStub());

describe("adding an exam on a dropping line (FR-DDA-187)", () => {
  it("FR-DDA-187: Add pressed again after a lost answer sends the same Idempotency-Key", async () => {
    const answers = [
      () => problem(502, "bad_gateway"),
      () => Response.json({ id: "0192f3a4-0000-7000-8000-0000000000e1" }, { status: 201 }),
    ];
    stub.routes[ROUTE] = () => (answers.shift() ?? (() => problem(500, "internal_error")))();
    const user = userEvent.setup();
    renderWithIntl(<NewExamCard onCreated={() => undefined} />);
    await user.type(screen.getByLabelText(en.name), "Unit Test 1");
    const add = screen.getByRole("button", { name: en.submit });
    await user.click(add);
    await waitFor(() => expect(stub.callsTo(ROUTE)).toHaveLength(1));
    await waitFor(() => expect(add).toBeEnabled());
    await user.click(add);
    await waitFor(() => expect(stub.callsTo(ROUTE)).toHaveLength(2));
    const [first, second] = stub.callsTo(ROUTE).map((call) => call.headers.get("Idempotency-Key"));
    expect(first).toBeTruthy();
    expect(second).toBe(first);
  });
});
