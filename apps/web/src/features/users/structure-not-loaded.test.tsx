import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { AffectedPicker } from "@/features/breaches/AffectedPicker";
import { ScopePicker } from "@/features/exports/parts";
import { RunChecksDialog } from "@/features/findings/RunChecks";
import { installBffStub, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { messages, renderWithIntl } from "@/test/render";
import { ScopeEditor } from "./parts";

const en = messages.englishOnly;
let stub: BffStub;

beforeEach(() => {
  stub = installBffStub("staff");
  const down = () => problem(503, "service_unavailable");
  stub.routes["GET /bff/api/v1/academic-years"] = down;
  stub.routes["GET /bff/api/v1/classes"] = down;
  stub.routes["GET /bff/api/v1/sections"] = down;
});
afterEach(uninstallBffStub);

describe("class lists that could not be loaded (FR-DDA-374)", () => {
  it("FR-DDA-374: choosing what a teacher may see does not say there are no classes", async () => {
    renderWithIntl(<ScopeEditor initial={[]} initialMode="chosen" errors={{}} />);
    expect(await screen.findByText(en.common.classesNotLoaded)).toBeInTheDocument();
    expect(screen.queryByText(en.school.users.scopeForm.noStructure)).toBeNull();
  });

  it("FR-DDA-374: the export's students picker does not say no classes are set up", async () => {
    const user = userEvent.setup();
    renderWithIntl(<ScopePicker errors={{}} />);
    await user.click(screen.getByRole("radio", { name: en.exports.scope.mode.classes }));
    expect(await screen.findByText(en.common.classesNotLoaded)).toBeInTheDocument();
    expect(screen.queryByText(en.exports.scope.noStructure)).toBeNull();
  });

  it("FR-DDA-374: a data check does not say there are no sections", async () => {
    const user = userEvent.setup();
    renderWithIntl(<RunChecksDialog />);
    await user.click(screen.getByRole("button", { name: en.findings.run.open }));
    expect(await screen.findByText(en.common.classesNotLoaded)).toBeInTheDocument();
    expect(screen.queryByText(en.findings.run.noSections)).toBeNull();
  });

  it("FR-DDA-374: the breach picker does not say the year has no sections", async () => {
    const user = userEvent.setup();
    renderWithIntl(<AffectedPicker breachId="b-1" onUse={() => {}} />);
    await user.click(screen.getByRole("button", { name: en.breaches.picker.open }));
    expect(await screen.findByText(en.common.classesNotLoaded)).toBeInTheDocument();
    expect(screen.queryByText(en.breaches.picker.noSections)).toBeNull();
  });
});
