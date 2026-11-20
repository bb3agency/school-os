"use client";

import { useState, type ReactNode } from "react";
import { DataTableV2, type ColumnV2 } from "@/components/console/DataTableV2";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { ErrorSummary } from "@/components/ui/ErrorSummary";
import { Eyebrow } from "@/components/ui/Eyebrow";
import { FilterChips, type FilterChip } from "@/components/ui/FilterChips";
import { HeroFigure } from "@/components/ui/HeroFigure";
import { TextAreaField, TextField } from "@/components/ui/Input";
import { Pagination } from "@/components/ui/Pagination";
import { SaveBar } from "@/components/ui/SaveBar";
import { SegmentedControl } from "@/components/ui/SegmentedControl";
import { Steps } from "@/components/ui/Steps";
import { Value } from "@/components/ui/Value";
import { formatCount, formatInr } from "@/lib/format";
import type { Loadable } from "@/lib/loadable";
import * as z from "@/lib/zod";

/*
 * The v1.0 components under worst-case data (docs/17 §4, §5; the break-ui method; the India
 * catalogue in the schoolos-design skill, references/review.md): long Telugu-origin and
 * multi-part names, a one-letter name, missing values, an unbreakable e-mail address, ₹ in
 * crores, zero, one and a hundred thousand rows, many filters, many errors, long step labels.
 * Synthetic fixtures only (invariant 11); "Demo data" is the calm case for comparison.
 */

type Case = "demo" | "worst";

interface SampleRow {
  id: string;
  name: string | null;
  cls: string | null;
  email: string | null;
  due: number | null;
  status: "due" | "paid" | "waived";
}

const LONG_NAME = "Venkata Naga Sai Lakshmi Narasimha Varaprasad Chowdary Bhimavarapu";
const LONG_CLASS = "Class XII · Bi.P.C. (Biology, Physics, Chemistry) · Section Sunflower";
const LONG_EMAIL =
  "venkatanagasailakshminarasimha.varaprasad.chowdary.bhimavarapu@sample-school.example";

const DEMO_ROWS: readonly SampleRow[] = [
  { id: "d1", name: "Sample student A", cls: "7-B", email: null, due: 12400, status: "due" },
  { id: "d2", name: "Sample student B", cls: "7-B", email: null, due: 0, status: "paid" },
];

/** 100 rows: the one-letter name, a missing name and class, crores, zero and negatives. */
function worstRows(): SampleRow[] {
  const names = [
    LONG_NAME,
    "A",
    null,
    "Mohammed Abdul Rahman Siddiqui-Qureshi",
    "Sample student with a name that goes on and on without stopping",
  ];
  const dues = [123456789.5, 0, null, -1250, 99999999999];
  return Array.from({ length: 100 }, (_, index) => ({
    id: `w${index}`,
    name: names[index % names.length] ?? null,
    cls: index % 7 === 2 ? null : index % 3 === 0 ? LONG_CLASS : `${(index % 12) + 1}-A`,
    email: index % 4 === 0 ? LONG_EMAIL : null,
    due: dues[index % dues.length] ?? null,
    status: index % 3 === 0 ? "due" : index % 3 === 1 ? "paid" : "waived",
  }));
}

const WORST_CHIPS: FilterChip[] = [
  { id: "class", label: "Class", value: LONG_CLASS },
  { id: "status", label: "Status", value: "Due" },
  { id: "from", label: "Admitted from", value: "01/06/2015" },
  { id: "to", label: "Admitted to", value: "31/05/2026" },
  { id: "guardian", label: "Guardian name contains", value: LONG_NAME },
  { id: "house", label: "House", value: "Sarvepalli Radhakrishnan" },
  { id: "transport", label: "Transport route", value: "Route 14B · Gajuwaka – Old Gajuwaka" },
];

function Block({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="space-y-2">
      <Eyebrow>{label}</Eyebrow>
      {children}
    </div>
  );
}

const emptySchema = z.object({});

/** The v1.0 components under a "Demo data / Worst case" switch (dev only, docs/17 §5). */
export function WorstCaseReference() {
  const [mode, setMode] = useState<Case>("worst");
  const worst = mode === "worst";
  const rows = worst ? worstRows() : DEMO_ROWS;
  const [chips, setChips] = useState<FilterChip[]>(WORST_CHIPS);
  const [attempt, setAttempt] = useState(0);
  const shownChips = worst ? chips : chips.slice(0, 1);

  const columns: ColumnV2<SampleRow>[] = [
    {
      key: "name",
      header: "Student",
      cell: (row) => (
        <span className="block max-w-[22rem] break-anywhere">
          <Value>{row.name}</Value>
        </span>
      ),
    },
    {
      key: "cls",
      header: "Class",
      name: "Class",
      cell: (row) => <Value>{row.cls}</Value>,
    },
    {
      key: "email",
      header: "Guardian e-mail",
      name: "Guardian e-mail",
      cell: (row) => (
        <span className="block max-w-[16rem] break-anywhere">
          <Value>{row.email}</Value>
        </span>
      ),
    },
    {
      key: "due",
      header: "Due (₹)",
      name: "Due",
      numeric: true,
      cell: (row) => <Value>{formatInr(row.due, "en")}</Value>,
    },
    {
      key: "status",
      header: "Status",
      name: "Status",
      cell: (row) =>
        row.status === "due" ? (
          <Badge tone="warning">Due</Badge>
        ) : row.status === "paid" ? (
          <Badge tone="success">Paid</Badge>
        ) : (
          <Badge tone="neutral">Waived by the management committee</Badge>
        ),
    },
  ];

  const empty: Loadable<readonly SampleRow[]> = { status: "ready", data: [] };
  const errors = worst
    ? [
        {
          fieldId: "wc-name",
          message: "Enter the student's full name as printed on the admission register",
        },
        {
          fieldId: "wc-note",
          message: `Shorten the note to 500 characters or fewer (it has ${formatCount(4812, "en")})`,
        },
        {
          fieldId: "wc-name",
          message: "Remove the digits from the name: names cannot contain 0-9",
        },
        {
          fieldId: "wc-note",
          message: "Remove the 12-digit number: SchoolOS never stores an Aadhaar number",
        },
      ]
    : [{ fieldId: "wc-name", message: "Enter the student's name" }];

  return (
    <div className="space-y-8">
      <SegmentedControl
        legend="Sample data"
        legendVisible
        value={mode}
        onValueChange={(value) => setMode(value === "demo" ? "demo" : "worst")}
        options={[
          { value: "demo", label: "Demo data" },
          { value: "worst", label: "Worst case" },
        ]}
      />

      <Block label="DataTableV2: many rows, long names, missing values, crores">
        <DataTableV2
          caption={worst ? "Fee dues, worst case (sample)" : "Fee dues, demo (sample)"}
          columns={columns}
          state={{ status: "ready", data: rows }}
          rowKey={(row) => row.id}
          chips={shownChips}
          onRemoveChip={(id) => setChips((list) => list.filter((chip) => chip.id !== id))}
          onClearFilters={() => setChips([])}
          emptyTitle="No dues"
          selection={{
            rowLabel: (row) => `Select ${row.name ?? "student without a name"}`,
            actions: (selected, clear) => (
              <Button variant="secondary" size="sm" onClick={clear}>
                Send reminder ({formatCount(selected.length, "en")})
              </Button>
            ),
          }}
          footer={
            <Pagination
              from={worst ? 99_901 : 1}
              to={worst ? 100_000 : 2}
              total={worst ? 1_23_45_678 : 2}
              hasPrevious={worst}
              hasNext={worst}
              onPrevious={() => undefined}
              onNext={() => undefined}
              pageSize={100}
              pageSizes={[25, 50, 100]}
              onPageSizeChange={() => undefined}
            />
          }
          stacked
        />
      </Block>

      <Block label="DataTableV2: first use, no results, error with retry, loading">
        <div className="grid gap-4 lg:grid-cols-2">
          <DataTableV2
            caption="Empty list (sample)"
            columns={columns}
            state={empty}
            rowKey={(row) => row.id}
            emptyTitle="No students yet"
            emptyBody="Import the admission register or add the first student."
            emptyAction={<Button variant="secondary">Import students</Button>}
          />
          <DataTableV2
            caption="No results (sample)"
            columns={columns}
            state={empty}
            rowKey={(row) => row.id}
            chips={[{ id: "q", label: "Search", value: LONG_NAME }]}
            onRemoveChip={() => undefined}
            onClearFilters={() => undefined}
            emptyTitle="No students yet"
          />
          <DataTableV2
            caption="Could not load (sample)"
            columns={columns}
            state={{ status: "error" }}
            rowKey={(row) => row.id}
            emptyTitle="No students yet"
            onRetry={() => undefined}
          />
          <DataTableV2
            caption="Loading (sample)"
            columns={columns}
            state={{ status: "loading" }}
            rowKey={(row) => row.id}
            emptyTitle="No students yet"
          />
        </div>
      </Block>

      <Block label="FilterChips: many and long">
        <FilterChips chips={WORST_CHIPS} onRemove={() => undefined} onClear={() => undefined} />
      </Block>

      <Block label="Steps: long labels, stopped at a step">
        <Steps
          label="Import steps (sample)"
          current={worst ? 3 : 1}
          steps={
            worst
              ? [
                  { id: "upload", label: "Upload the admission register spreadsheet" },
                  { id: "map", label: "Match each column to a SchoolOS field" },
                  { id: "check", label: "Check names, dates of birth and classes" },
                  { id: "dupes", label: "Resolve possible duplicates and siblings", failed: true },
                  { id: "review", label: "Review the summary" },
                  { id: "import", label: "Import (can be undone for 24 hours)" },
                ]
              : [
                  { id: "upload", label: "Upload" },
                  { id: "map", label: "Match columns" },
                  { id: "import", label: "Import" },
                ]
          }
        />
      </Block>

      <Block label="ErrorSummary + SaveBar: many errors, long messages">
        <form
          noValidate
          className="space-y-4 rounded-xl border border-border bg-surface p-4 sm:p-5"
          onSubmit={(event) => {
            event.preventDefault();
            setAttempt((n) => n + 1);
          }}
        >
          {attempt > 0 ? <ErrorSummary attempt={attempt} errors={errors} /> : null}
          <TextField
            id="wc-name"
            label="Full name as printed on the admission register"
            name="wc-name"
            defaultValue={worst ? LONG_NAME : ""}
            error={attempt > 0 ? errors[0]?.message : undefined}
          />
          <TextAreaField
            id="wc-note"
            label="Note for the office"
            name="wc-note"
            error={attempt > 0 && worst ? errors[1]?.message : undefined}
          />
          <SaveBar dirty={worst}>
            <Button type="button" variant="secondary">
              Discard
            </Button>
            <Button type="submit">Save</Button>
          </SaveBar>
        </form>
      </Block>

      <Block label="ActionDialog: long title, consequence line, slow submit">
        <ActionDialog
          triggerLabel={worst ? "Cancel 1,284 receipts" : "Cancel receipt"}
          triggerVariant="secondary"
          title={
            worst
              ? `Cancel 1,284 receipts for ${LONG_NAME} and 37 siblings across four academic years`
              : "Cancel receipt"
          }
          description="Sample only: nothing is sent."
          consequence={
            worst
              ? "Each receipt keeps its number and shows as cancelled on the day book; the amounts go back to the students' dues and the principal must approve each refund."
              : "The receipt keeps its number and shows as cancelled."
          }
          confirmLabel="Cancel receipts"
          confirmVariant="danger"
          schema={emptySchema}
          submit={() => new Promise((resolve) => setTimeout(() => resolve({}), 1500))}
        />
      </Block>

      <Block label="HeroFigure: ₹ in crores, zero">
        <div className="grid gap-4 sm:grid-cols-3">
          <HeroFigure
            label="Collected this year"
            value={formatInr(worst ? 98765432109.75 : 1240500, "en")}
          />
          <HeroFigure label="Due today" value={formatInr(0, "en")} size="md" />
          <HeroFigure
            label="Students"
            value={formatCount(worst ? 1_23_456 : 1240, "en")}
            size="md"
          />
        </div>
      </Block>
    </div>
  );
}
