"use client";

import { useState, type FormEvent, type ReactNode } from "react";
import { Checklist } from "@/components/form/Checklist";
import { ChoiceCards } from "@/components/form/ChoiceCards";
import { Combobox } from "@/components/form/Combobox";
import type { DayMark } from "@/components/form/Calendar";
import { DateField } from "@/components/form/DateField";
import { FileField } from "@/components/form/FileField";
import { FilterToolbar } from "@/components/form/FilterToolbar";
import { InfoTip, Tooltip } from "@/components/form/InfoTip";
import { InlineEdit } from "@/components/form/InlineEdit";
import { MoneyField } from "@/components/form/MoneyField";
import { MultiSelect } from "@/components/form/MultiSelect";
import { NumberField } from "@/components/form/NumberField";
import type { ChoiceOption } from "@/components/form/options";
import { PeriodField, type Period } from "@/components/form/PeriodField";
import { SettingRow, SettingRows } from "@/components/form/SettingRow";
import { Badge } from "@/components/ui/Badge";
import { Button, IconButton } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { Eyebrow } from "@/components/ui/Eyebrow";
import { Icon } from "@/components/ui/Icon";
import { SearchInput } from "@/components/ui/Input";
import { SegmentedControl } from "@/components/ui/SegmentedControl";
import { SelectField } from "@/components/ui/Select";
import { Steps } from "@/components/ui/Steps";

/*
 * The form and chooser components (docs/17 §4.6) under calm and worst-case data: names of 80
 * characters, 5,000 options, nothing to choose, ₹99,99,99,999, errors and disabled states.
 * Synthetic fixtures only (invariant 11).
 */

const LONG_NAME =
  "Venkata Naga Sai Lakshmi Narasimha Varaprasad Chowdary Bhimavarapu Satyanarayana Rao";

const FEW: readonly ChoiceOption[] = [
  { value: "a", label: "Sample teacher A", description: "Class teacher, 7-B" },
  { value: "b", label: "Sample teacher B", description: "Mathematics" },
  { value: "c", label: "Sample clerk C", description: "Office" },
];

/** 5,000 people: one long name, one without letters to break at, one not choosable. */
const MANY: readonly ChoiceOption[] = Array.from({ length: 5000 }, (_, index) => ({
  value: `p${index}`,
  label:
    index === 0
      ? LONG_NAME
      : index === 1
        ? "venkatanagasailakshminarasimhavaraprasadchowdarybhimavarapusatyanarayanarao"
        : `Sample student ${index}`,
  description: `Admission no. ${1000 + index}`,
  disabled: index === 2,
}));

function sampleMark(day: string): DayMark | null {
  if (day.endsWith("-15")) return { kind: "closed", label: "Sample festival" };
  if (day >= `${day.slice(0, 7)}-24` && day <= `${day.slice(0, 7)}-28`) {
    return { kind: "closed", label: "Sample vacation with a name that is long enough to wrap" };
  }
  return null;
}

function Block({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="space-y-3">
      <Eyebrow>{label}</Eyebrow>
      {children}
    </div>
  );
}

/** Dev only, behind the reference page's guard (docs/17 §5). */
export function FormReference() {
  const [mode, setMode] = useState("worst");
  const worst = mode === "worst";
  const people = worst ? MANY : FEW;
  const [amount, setAmount] = useState("999999999.5");
  const [period, setPeriod] = useState<Period>({ from: "2026-12-01", to: "2026-12-03" });
  const [view, setView] = useState(LONG_NAME.slice(0, 40));
  const [klass, setKlass] = useState<Record<string, string>>({ class: "7" });
  const [filter, setFilter] = useState("Sample");

  return (
    <Card title="Forms and choosers" description="docs/17 §4.6. Press Tab, Down, Enter, Escape.">
      <div className="space-y-8">
        <SegmentedControl
          legend="Sample choices"
          value={mode}
          onValueChange={setMode}
          options={[
            { value: "demo", label: "A few" },
            { value: "worst", label: "5,000" },
          ]}
        />
        <Block label="Combobox: long list, search and go on, nothing to choose, error, disabled">
          <div className="grid gap-4 md:grid-cols-3">
            <Combobox
              key={mode}
              label="Follow-up by (optional)"
              options={people}
              placeholder="Not assigned"
            />
            <Combobox
              label="Find a student"
              hint="Answers after a short pause, like the server."
              search={(query) =>
                new Promise<readonly ChoiceOption[]>((resolve) => {
                  window.setTimeout(
                    () => resolve(MANY.filter((row) => row.label.includes(query)).slice(0, 8)),
                    600,
                  );
                })
              }
              onPick={() => undefined}
            />
            <Combobox label="Fee head" options={[]} error="Choose one of the fee heads." />
            <Combobox label="Section" options={FEW} defaultValue="a" disabled />
          </div>
        </Block>
        <Block label="MultiSelect: long list, limit, error">
          <div className="grid gap-4 md:grid-cols-3">
            <MultiSelect
              key={mode}
              label="Who attended"
              options={people}
              defaultValue={worst ? ["p0", "p1"] : []}
            />
            <MultiSelect label="Teachers (2 at most)" options={FEW} limit={2} />
            <MultiSelect label="Sections" options={[]} error="Choose at least one section." />
          </div>
        </Block>
        <Block label="DateField and PeriodField: holidays, limits, error, disabled">
          <div className="grid gap-4 md:grid-cols-3">
            <DateField label="Next follow-up (optional)" dayMark={sampleMark} />
            <DateField
              label="Date of birth"
              defaultValue="2012-02-29"
              min="1990-01-01"
              max="2026-12-03"
              required
            />
            <DateField label="Cheque date" error="Enter the date on the cheque." />
            <DateField label="Receipt date" defaultValue="2026-12-03" disabled />
          </div>
          <PeriodField
            legend="Report period"
            today="2026-12-03"
            value={period}
            onValueChange={setPeriod}
            note="Dates are Indian time."
          />
        </Block>
        <Block label="MoneyField and NumberField: crores, limits, errors, disabled">
          <div className="grid gap-4 md:grid-cols-3">
            <MoneyField label="Amount" value={amount} onValueChange={setAmount} large />
            <MoneyField label="Cap" defaultValue="12500.50" wholeRupees />
            <MoneyField label="Refund" defaultValue="0" error="Enter more than ₹0." />
            <MoneyField label="Balance" defaultValue="4800" disabled />
            <NumberField label="Maximum marks" min={1} max={100} defaultValue="80" unit="marks" />
            <NumberField label="Half marks" decimals={1} step={0.5} min={0} max={5} />
          </div>
        </Block>
        <Block label="ChoiceCards: long text, disabled, error">
          <ChoiceCards
            name="reference-choice"
            legend="Who may see this document?"
            hint="You can change this later."
            defaultValue="school"
            columns={2}
            error={worst ? "Choose who may see it." : undefined}
            options={[
              { value: "school", label: "Everyone in the school", description: "A notice." },
              {
                value: "office",
                label: worst ? LONG_NAME : "The office",
                description:
                  "Only the owner, the principal and the office; teachers do not find it, and Ask does not answer from it for them.",
                icon: "lock",
              },
              {
                value: "parents",
                label: "Parents",
                description: "Not switched on.",
                disabled: true,
              },
            ]}
          />
        </Block>
        <Block label="FileField: choose or drop, refused kind">
          <FileField
            name="reference-file"
            label="Scan of the certificate"
            hint="PDF or JPG, up to 25 MB."
            title="Choose the files, or drag them here"
            accept=".pdf,.jpg,.jpeg"
            multiple
            check={(files) =>
              files.some((file) => !/\.(pdf|jpe?g)$/i.test(file.name))
                ? "Choose PDF or JPG files only."
                : null
            }
          />
        </Block>
        <Block label="FilterToolbar with saved views; SearchInput with clear">
          <FilterToolbar
            label="Find students"
            onSubmit={(event: FormEvent) => event.preventDefault()}
            search={
              <SearchInput
                label="Name or admission number"
                labelVisible
                value={filter}
                onChange={(event) => setFilter(event.target.value)}
                onClear={() => setFilter("")}
                clearLabel="Clear the search"
              />
            }
            filters={
              <SelectField
                label="Class"
                value={klass.class ?? ""}
                onChange={(event) =>
                  setKlass(event.target.value ? { class: event.target.value } : {})
                }
                placeholder="All"
                options={[
                  { value: "7", label: "Class VII" },
                  { value: "8", label: "Class VIII" },
                ]}
              />
            }
            more={<NumberField label="Roll number" min={1} />}
            actions={<Button type="submit">Search</Button>}
            activeCount={Object.keys(klass).length}
            views={{
              listId: "dev-reference",
              values: klass,
              onApply: (values) => setKlass({ ...values }),
            }}
          />
        </Block>
        <Block label="InlineEdit, InfoTip, Tooltip, SettingRow">
          <SettingRows label="Sample settings">
            <SettingRow
              title={worst ? LONG_NAME : "Quiet hours"}
              details="No messages leave between these hours."
              info={{ about: "quiet hours", text: "Parents are never woken by a fee reminder." }}
            >
              <span className="num text-sm">21:00–07:00</span>
              <Button size="sm" variant="secondary">
                Change
              </Button>
            </SettingRow>
            <SettingRow title="Name of the view">
              <InlineEdit label="Name of the view" value={view} onSave={setView} />
            </SettingRow>
          </SettingRows>
          <p className="text-sm">
            Regularised <InfoTip about="Regularised">Marked present later, with a reason.</InfoTip>{" "}
            <Tooltip label="Print this page">
              <IconButton label="Print this page" title={undefined}>
                <Icon name="printer" className="size-4" />
              </IconButton>
            </Tooltip>
          </p>
        </Block>
        <Block label="Checklist and Steps (one line on a phone)">
          <Checklist
            label="Sample go-live steps"
            items={[
              {
                id: "one",
                title: "Classes and sections",
                state: "done",
                status: <Badge tone="success">Done</Badge>,
                detail: "12 classes, 24 sections",
              },
              {
                id: "two",
                title: worst ? LONG_NAME : "Admission register",
                state: "todo",
                status: <Badge tone="warning">To do</Badge>,
                detail: "0 of 1,284 students checked",
                help: "Import the register, then check what is missing.",
                action: (
                  <Button size="sm" variant="secondary">
                    Import the register
                  </Button>
                ),
              },
              {
                id: "three",
                title: "Staff logins",
                state: "locked",
                status: <Badge tone="neutral">Not visible to you</Badge>,
                help: "Ask the principal to check it.",
              },
              {
                id: "four",
                title: "Fees",
                state: "off",
                status: <Badge tone="neutral">Not needed</Badge>,
              },
            ]}
          />
          <Steps
            label="Import steps, sample"
            current={1}
            steps={[
              { id: "a", label: "Upload the file" },
              { id: "b", label: "Match the columns to SchoolOS" },
              { id: "c", label: "Check the rows" },
              { id: "d", label: "Add the students" },
            ]}
          />
          <p className="text-xs text-ink-muted">
            <Icon name="info" className="inline size-3.5" /> Below 640px only the current step shows
            its label.
          </p>
        </Block>
      </div>
    </Card>
  );
}
