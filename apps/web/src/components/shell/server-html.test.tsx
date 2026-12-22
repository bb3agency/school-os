import type * as Navigation from "next/navigation";
import { NextIntlClientProvider } from "next-intl";
import { renderToString } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { Button } from "@/components/ui/Button";
import { KpiCard } from "@/components/ui/StatCard";
import { DataTable } from "@/components/ui/Table";
import { messages } from "@/test/render";
import { AppShell } from "./AppShell";

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return { ...actual, usePathname: () => "/students" };
});

describe("server HTML of the console has no style attributes (CSP, SEC-010)", () => {
  it("AppShell with buttons, KPI cards and a data table renders no inline style", () => {
    const html = renderToString(
      <NextIntlClientProvider locale="en" messages={messages.englishOnly} timeZone="Asia/Kolkata">
        <AppShell
          homeHref="/"
          navLabel="Main"
          sections={[
            {
              id: "records",
              label: "Records",
              items: [{ href: "/students", label: "Students", icon: "users" }],
            },
          ]}
          topbarActions={<Button variant="secondary">Tool</Button>}
        >
          <h1>Page</h1>
          <KpiCard label="Open checks" value="12" unavailableLabel="Not available" />
          <Button loading disabled>
            Working…
          </Button>
          <DataTable
            caption="Sample"
            columns={[{ key: "name", header: "Name", cell: (row: { id: string }) => row.id }]}
            state={{ status: "ready", data: [{ id: "Sample student A" }] }}
            rowKey={(row) => row.id}
            emptyTitle="Nothing yet"
          />
        </AppShell>
      </NextIntlClientProvider>,
    );
    expect(html).toContain("Sample student A");
    expect(html).not.toMatch(/\sstyle=/);
  });
});
