"use client";

import { useState, type ReactNode } from "react";
import { BarChart } from "@/components/charts/BarChart";
import { BarList } from "@/components/charts/BarList";
import { LineChart } from "@/components/charts/LineChart";
import { daysIn, YearCalendar, type DayKey } from "@/components/charts/YearCalendar";
import { Button } from "@/components/ui/Button";
import { CopyButton } from "@/components/ui/CopyButton";
import { EmptyState } from "@/components/ui/EmptyState";
import { ExpandableText } from "@/components/ui/ExpandableText";
import { Eyebrow } from "@/components/ui/Eyebrow";
import { JobProgress } from "@/components/ui/JobProgress";
import { LoadMore } from "@/components/ui/LoadMore";
import { MetricRow } from "@/components/ui/MetricRow";
import { NewItemsPill } from "@/components/ui/NewItemsPill";
import { ProgressRing } from "@/components/ui/ProgressRing";
import { SegmentedControl } from "@/components/ui/SegmentedControl";
import { SwipeActions } from "@/components/ui/SwipeActions";
import { useToast } from "@/components/ui/Toaster";
import { formatCount, formatInr } from "@/lib/format";

/*
 * Charts, data display and feedback (docs/17 §4.6a, §4.7; FR-UI-020..034) under the "Demo data /
 * Worst case" switch. Synthetic fixtures only (invariant 11).
 */

const LONG = "Venkata Naga Sai Lakshmi Narasimha Varaprasad Chowdary Bhimavarapu of Class XII-A";
const MONTHS = [
  "2026-06",
  "2026-07",
  "2026-08",
  "2026-09",
  "2026-10",
  "2026-11",
  "2026-12",
  "2027-01",
  "2027-02",
  "2027-03",
];
const DAY_KEYS: DayKey[] = [
  { id: "present", label: "Present", look: "quiet" },
  { id: "late", label: "Late", look: "half", listDates: true },
  { id: "absent", label: "Absent", look: "strong", listDates: true },
  { id: "leave", label: "Leave", look: "ring", listDates: true },
];
const SHARE_KEYS: DayKey[] = [
  { id: "s1", label: "Under 70% present", look: "step1" },
  { id: "s2", label: "70% to 85%", look: "step2" },
  { id: "s3", label: "85% to 95%", look: "step3" },
  { id: "s4", label: "95% and over", look: "step4" },
];

/** A made-up year: Sundays unmarked, every `odd` days something other than present. */
function sampleDays(odd: number, pick: (n: number) => string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const month of MONTHS) {
    for (let day = 1; day <= daysIn(month); day += 1) {
      const date = `${month}-${String(day).padStart(2, "0")}`;
      const weekday = new Date(`${date}T00:00:00Z`).getUTCDay();
      if (weekday === 0) continue;
      const n = day * 7 + Number(month.slice(5)) * 3;
      out[date] = n % odd === 0 ? pick(n) : pick(0);
    }
  }
  return out;
}

function Block({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0 space-y-2">
      <Eyebrow>{label}</Eyebrow>
      {children}
    </div>
  );
}

function ToastSamples({ worst }: { worst: boolean }) {
  const toast = useToast();
  return (
    <div className="flex flex-wrap gap-2">
      <Button
        variant="secondary"
        onClick={() =>
          toast.show({
            title: worst ? `Dates confirmed for ${LONG}` : "Dates confirmed",
            action: {
              label: "Undo",
              onSelect: () => void toast.show({ title: "Confirmation undone", tone: "info" }),
            },
          })
        }
      >
        Toast with Undo
      </Button>
      <Button
        variant="secondary"
        onClick={() => {
          for (let n = 1; n <= 5; n += 1) toast.show({ title: `Result ${n} of 5` });
        }}
      >
        Five toasts at once
      </Button>
    </div>
  );
}

export function ChartsReference() {
  const [mode, setMode] = useState<"demo" | "worst">("worst");
  const worst = mode === "worst";
  const count = worst ? 31 : 9;
  const amounts = Array.from({ length: count }, (_, n) =>
    worst
      ? n === 4
        ? 99_99_99_999
        : n === 9
          ? -12_50_00_000
          : n % 7 === 0
            ? 0
            : ((n * 37) % 11) * 4_500_000
      : ((n * 5) % 7) * 12_400,
  );
  const exams = worst
    ? ["Half-yearly examination of the whole school", "Unit test 2", "Pre-board", "Annual"]
    : ["Unit test 1", "Unit test 2", "Half-yearly"];
  return (
    <div className="space-y-8">
      <SegmentedControl
        legend="Chart data"
        legendVisible
        value={mode}
        onValueChange={(value) => setMode(value === "demo" ? "demo" : "worst")}
        options={[
          { value: "demo", label: "Demo data" },
          { value: "worst", label: "Worst case" },
        ]}
      />
      <Block label="BarChart: a day with more refunds than receipts, crores, days with nothing">
        <div className="rounded-xl border border-border bg-surface p-4">
          <BarChart
            title={worst ? `Net collected each day by ${LONG}` : "Net collected each day"}
            summary="The sentence under the title says what the picture shows."
            pointHeader="Date"
            points={amounts.map((_, n) => ({
              id: String(n),
              label: `${n + 1} Nov`,
              name: `${String(n + 1).padStart(2, "0")}/11/2026`,
            }))}
            series={[
              {
                id: "net",
                label: "Net collected",
                values: amounts,
                texts: amounts.map((amount) => formatInr(amount, "en") ?? ""),
              },
            ]}
          />
        </div>
      </Block>
      <div className="grid gap-4 lg:grid-cols-2">
        <Block label="BarChart: two series, a suppressed count">
          <div className="rounded-xl border border-border bg-surface p-4">
            <BarChart
              title="Students on roll"
              summary="Boys and girls by class. Counts under 5 are not shown."
              pointHeader="Class"
              points={["VI", "VII", "VIII", "IX", "X"].map((id) => ({ id, label: id }))}
              series={[
                {
                  id: "g",
                  label: "Girls",
                  values: [32, 41, worst ? null : 38, 44, 29],
                  texts: ["32", "41", worst ? "Fewer than 5" : "38", "44", "29"],
                },
                {
                  id: "b",
                  label: "Boys",
                  values: [36, 30, 40, 39, 33],
                  texts: ["36", "30", "40", "39", "33"],
                },
              ]}
            />
          </div>
        </Block>
        <Block label="LineChart: a missing exam, long exam names">
          <div className="rounded-xl border border-border bg-surface p-4">
            <LineChart
              title="Overall marks, exam by exam"
              summary="From 61% to 72%."
              pointHeader="Exam"
              range={[0, 100]}
              points={exams.map((label) => ({ id: label, label }))}
              series={[
                {
                  id: "child",
                  label: worst ? LONG : "This student",
                  values: worst ? [61, 64, null, 72] : [61, 64, 72],
                  texts: worst ? ["61%", "64%", "No marks", "72%"] : ["61%", "64%", "72%"],
                },
                {
                  id: "class",
                  label: "Class average",
                  values: exams.map((_, n) => 58 + n * 2),
                  texts: exams.map((_, n) => `${58 + n * 2}%`),
                },
              ]}
            />
          </div>
        </Block>
      </div>
      <Block label="YearCalendar: one child's register, one class's share present">
        <div className="grid gap-4 lg:grid-cols-2">
          <div className="rounded-xl border border-border bg-surface p-4">
            <YearCalendar
              title="Attendance day by day"
              summary="Sample data. Sundays are not marked."
              months={MONTHS}
              keys={DAY_KEYS}
              days={sampleDays(worst ? 5 : 23, (n) =>
                n === 0 ? "present" : n % 3 === 0 ? "late" : n % 2 === 0 ? "leave" : "absent",
              )}
            />
          </div>
          <div className="rounded-xl border border-border bg-surface p-4">
            <YearCalendar
              title="Share of the class present"
              summary="Darker means more of the class came."
              months={MONTHS}
              keys={SHARE_KEYS}
              days={sampleDays(3, (n) => `s${n === 0 ? 4 : (n % 3) + 1}`)}
            />
          </div>
        </div>
      </Block>
      <Block label="BarList: the parts of one whole (instead of a donut)">
        <BarList
          caption="Collected by mode (sample)"
          nameHeader="Mode"
          extraHeaders={["Receipts"]}
          valueHeader="Net (₹)"
          share
          rows={[
            {
              id: "upi",
              name: worst ? LONG : "UPI",
              value: 99_99_99_999,
              text: "99,99,99,999.00",
              extra: [formatCount(1_23_456, "en")],
            },
            { id: "cash", name: "Cash", value: 45_00_000, text: "45,00,000.00", extra: ["312"] },
            { id: "cheque", name: "Cheque", value: 0, text: "0.00", extra: ["0"] },
          ]}
        />
      </Block>
      <Block label="MetricRow: many numbers in one card, with the change since last time">
        <MetricRow
          label="Key numbers (sample)"
          unavailableLabel="Not available"
          items={[
            {
              id: "net",
              label: worst ? `Net collected from ${LONG}` : "Net collected",
              value: worst ? "₹99,99,99,999.00" : "₹1,24,500.00",
              change: { direction: "up", text: "12% more than 01/10/2026 to 09/10/2026" },
            },
            { id: "students", label: "Students", value: "1,240", hint: "32 left this year" },
            { id: "zero", label: "Refunded", value: "₹0.00" },
            { id: "none", label: "Not counted yet", value: null },
            {
              id: "fleet",
              label: "Healthy deployments",
              value: "11/12",
              aside: <ProgressRing value={92} label="Healthy deployments" size="sm" color={3} />,
            },
          ]}
        />
      </Block>
      <Block label="JobProgress: counted, not counted, waiting, stopped">
        <div className="grid gap-4 lg:grid-cols-2">
          <JobProgress
            state="running"
            title={worst ? `Sending to the parents of ${LONG}` : "Sending messages"}
            done={worst ? 99_999 : 320}
            total={worst ? 1_00_000 : 1_200}
          >
            You can leave this page.
          </JobProgress>
          <JobProgress state="running" title="Checking every row" />
          <JobProgress state="waiting" title="Waiting for the file to be read" />
          <JobProgress
            state="stopped"
            title="Stopped after a problem"
            done={120}
            total={400}
            actions={<Button variant="secondary">Try again</Button>}
          >
            120 report cards were made. The rest were not.
          </JobProgress>
        </div>
      </Block>
      <Block label="SwipeActions, ExpandableText, CopyButton, LoadMore, NewItemsPill">
        <div className="space-y-4 rounded-xl border border-border bg-surface p-4">
          <NewItemsPill count={worst ? 1240 : 3} onShow={() => undefined} />
          <SwipeActions
            name="Export ready"
            actions={[
              { id: "read", label: "Mark as read", icon: "check", onSelect: () => undefined },
            ]}
          >
            <p className="py-1 break-anywhere">
              {worst ? `Export ready for ${LONG}` : "Export ready"}
            </p>
          </SwipeActions>
          <ExpandableText lines={3} label="Sample note">
            {worst ? `${LONG}. `.repeat(12) : "A short note."}
          </ExpandableText>
          <div className="flex flex-wrap items-center gap-3">
            <CopyButton text="https://school.example/p/abc" label="Copy link" />
            <CopyButton icon text="RCT/2026-27/000042" label="Copy receipt number" />
            <CopyButton text="" label="Copy nothing" />
          </div>
          <LoadMore shown={worst ? 5_000 : 50} hasMore loading={false} onMore={() => undefined} />
        </div>
      </Block>
      <Block label="Toasts: Undo (F8 reaches it), a queue">
        <ToastSamples worst={worst} />
      </Block>
      <Block label="EmptyState drawings">
        <div className="grid gap-4 sm:grid-cols-2">
          <EmptyState illustration="quiet-bell" title="No notifications" body="Sample only." />
          <EmptyState illustration="all-done" title="All done" body="Sample only." />
        </div>
      </Block>
    </div>
  );
}
