import { screen } from "@testing-library/react";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { messages, renderWithIntl } from "@/test/render";
import { JobDetailScreen } from "./JobDetailScreen";

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/platform/jobs",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

/**
 * The job page of the operator console (wave F15; FR-PLT-118..119): the invoice run and the
 * audit chain check, their status, counts, error and times; 404 (not the creator and no
 * platform.audit.read) shows "not found" with who can open a job. Synthetic control-plane data.
 */
const jm = messages.en.platform.jobs;
const OP = "0192f3a4-0000-7000-8000-0000000000f1";
const JOB = "0192f3a4-0000-7000-8000-00000000j001";
const PATH = `GET /bff/api/v1/platform/jobs/${JOB}`;
let stub: BffStub;

const INVOICE_RUN = {
  id: JOB,
  task_name: "billing.generate_invoices",
  idempotency_key: "invoices.generate:2026-11",
  status: "failed",
  progress: { due: 1234, generated: 1230, failed: 4 },
  error: "4 subscriptions could not be invoiced",
  started_at: "2026-11-01T00:30:00Z",
  finished_at: "2026-11-01T00:31:00Z",
};

beforeEach(() => {
  stub = installBffStub("operator");
  stub.routes["GET /bff/api/v1/platform/me"] = () =>
    Response.json({
      operator_id: OP,
      roles: ["billing_admin"],
      permissions: ["platform.invoices.read"],
      step_up_fresh: true,
    });
});
afterEach(() => {
  uninstallBffStub();
});

describe("job page (FR-PLT-118..119)", () => {
  it("shows an invoice run with its counts, error and times, and the way to invoices", async () => {
    stub.routes[PATH] = () => Response.json(INVOICE_RUN);
    renderWithIntl(<JobDetailScreen jobId={JOB} />);
    expect(
      await screen.findByRole("heading", { level: 1, name: jm.taskNames.generateInvoices }),
    ).toBeVisible();
    expect(screen.getByText(jm.statuses.failed)).toBeInTheDocument();
    expect(screen.getByText(jm.errorTitle)).toBeInTheDocument();
    expect(screen.getByText(INVOICE_RUN.error)).toBeInTheDocument();
    expect(screen.getByText(jm.progress.due)).toBeInTheDocument();
    expect(screen.getByText("1,234")).toBeInTheDocument();
    expect(screen.getByText(jm.progress.generated)).toBeInTheDocument();
    expect(screen.getByText("invoices.generate:2026-11")).toBeInTheDocument();
    expect(screen.queryByText(jm.runningTitle)).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: jm.back.generateInvoices })).toHaveAttribute(
      "href",
      expect.stringMatching(/[/]platform[/]invoices$/),
    );
  });

  it("shows a running chain check as running, with yes/no and unknown fields", async () => {
    stub.routes[PATH] = () =>
      Response.json({
        ...INVOICE_RUN,
        task_name: "platform.audit_verify",
        idempotency_key: "audit.verify:x",
        status: "running",
        progress: { ok: true, checked: 12, new_field: "x" },
        error: null,
        started_at: new Date(Date.now() - 60_000).toISOString(),
        finished_at: null,
      });
    renderWithIntl(<JobDetailScreen jobId={JOB} />);
    expect(
      await screen.findByRole("heading", { level: 1, name: jm.taskNames.auditVerify }),
    ).toBeVisible();
    expect(screen.getByText(jm.runningTitle)).toBeInTheDocument();
    expect(screen.getByText(jm.notFinished)).toBeInTheDocument();
    expect(screen.getByText(messages.en.common.yes)).toBeInTheDocument();
    expect(screen.getByText("Other result (new_field)")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: jm.back.auditVerify })).toHaveAttribute(
      "href",
      expect.stringMatching(/[/]platform[/]audit$/),
    );
  });

  it("says a job still running after the longest a job may run was cut off (FR-QA5-138)", async () => {
    stub.routes[PATH] = () =>
      Response.json({
        ...INVOICE_RUN,
        status: "running",
        error: null,
        started_at: new Date(Date.now() - 31 * 60_000).toISOString(),
        finished_at: null,
      });
    renderWithIntl(<JobDetailScreen jobId={JOB} />);
    expect(await screen.findByText(jm.staleTitle)).toBeInTheDocument();
    expect(screen.getByText(jm.staleBody)).toBeInTheDocument();
    expect(screen.getByText(jm.statuses.stopped)).toBeInTheDocument();
    expect(screen.queryByText(jm.runningTitle)).not.toBeInTheDocument();
    expect(screen.queryByText(jm.statuses.running)).not.toBeInTheDocument();
  });

  it("names a task this console does not know by its task name", async () => {
    stub.routes[PATH] = () =>
      Response.json({ ...INVOICE_RUN, task_name: "platform.future_task", progress: null });
    renderWithIntl(<JobDetailScreen jobId={JOB} />);
    expect(
      await screen.findByRole("heading", { level: 1, name: "Job platform.future_task" }),
    ).toBeVisible();
    expect(screen.getByText(jm.progressEmpty)).toBeInTheDocument();
  });

  it("shows not found with who can open a job and the way back", async () => {
    stub.routes[PATH] = () => problem(404, "not_found");
    renderWithIntl(<JobDetailScreen jobId={JOB} />);
    expect(await screen.findByText(jm.notFoundTitle)).toBeInTheDocument();
    expect(screen.getByText(jm.notFoundBody)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: jm.backToDashboard })).toHaveAttribute(
      "href",
      expect.stringMatching(/[/]platform$/),
    );
  });

  it("says how to recover when the load fails", async () => {
    stub.routes[PATH] = () => problem(500, "internal");
    renderWithIntl(<JobDetailScreen jobId={JOB} />);
    expect(await screen.findByText(messages.en.common.loadErrorTitle)).toBeInTheDocument();
  });
});
