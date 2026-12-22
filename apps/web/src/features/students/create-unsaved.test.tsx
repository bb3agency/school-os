import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { resetUnsavedGuardForTesting } from "@/features/sheets/unsaved";
import { PERM, permissionsFrom } from "./me";
import { installBffStub, problem, uninstallBffStub } from "@/test/bff-stub";
import { messages, renderWithIntl } from "@/test/render";
import { CreateStudentForm } from "./CreateStudent";

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  const router = { push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() };
  return { ...actual, usePathname: () => "/students/new", useRouter: () => router };
});

beforeEach(() => {
  const stub = installBffStub("staff");
  stub.routes["GET /bff/api/v1/students/next-admission-no"] = () => problem(404, "not_found");
});

afterEach(() => {
  vi.restoreAllMocks();
  uninstallBffStub();
  resetUnsavedGuardForTesting();
});

describe("adding a student and leaving half way (FR-DDA-193)", () => {
  it("FR-DDA-193: Cancel or a reload asks before the typed record is lost", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    const user = userEvent.setup();
    renderWithIntl(<CreateStudentForm permissions={permissionsFrom([PERM.create])} />);
    const reload = () => {
      const event = new Event("beforeunload", { cancelable: true });
      window.dispatchEvent(event);
      return event.defaultPrevented;
    };
    // Nothing typed: nothing is asked.
    expect(reload()).toBe(false);

    await user.type(
      screen.getByLabelText(messages.en.students.create.fullName),
      "Synthetica Sunil",
    );
    await waitFor(() => expect(reload()).toBe(true));
    await user.click(screen.getByRole("link", { name: messages.en.common.cancel }));
    expect(confirm).toHaveBeenCalledWith(messages.en.students.create.leaveWarning);
  });
});
