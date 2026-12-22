import { screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { renderWithIntl } from "@/test/render";
import { me } from "@/test/school-fixtures";
import { useStaffMe } from "@/lib/bff/staff-me";
import type * as Navigation from "@/i18n/navigation";
import { MeCatchUp } from "./MeCatchUp";

const router = vi.hoisted(() => ({
  push: vi.fn(),
  replace: vi.fn(),
  refresh: vi.fn(),
  prefetch: vi.fn(),
}));
vi.mock("@/i18n/navigation", async (importOriginal) => ({
  ...(await importOriginal<typeof Navigation>()),
  useRouter: () => router,
}));

let stub: BffStub;

beforeEach(() => {
  stub = installBffStub("staff");
  router.refresh.mockClear();
});

afterEach(() => uninstallBffStub());

function Loaded() {
  return useStaffMe() ? <p>loaded</p> : null;
}

describe("a console drawn without GET /me (FR-DDA-185)", () => {
  it("FR-DDA-185: draws the layout again once /me answers in the browser", async () => {
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["attendance.read"]));
    renderWithIntl(
      <>
        <MeCatchUp />
        <Loaded />
      </>,
    );
    await screen.findByText("loaded");
    await waitFor(() => expect(router.refresh).toHaveBeenCalledTimes(1));
  });

  it("FR-DDA-185: asks for nothing while /me still fails", async () => {
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json({ status: 403, code: "forbidden" }, { status: 403 });
    renderWithIntl(<MeCatchUp />);
    await waitFor(() => expect(stub.calls.length).toBeGreaterThan(0));
    expect(router.refresh).not.toHaveBeenCalled();
  });
});
