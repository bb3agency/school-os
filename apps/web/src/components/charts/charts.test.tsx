import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderToString } from "react-dom/server";
import { NextIntlClientProvider } from "next-intl";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { intlErrors, messages, renderWithIntl } from "@/test/render";
import { BarChart } from "./BarChart";
import { BarList, sharesOf } from "./BarList";
import { axisNumber, changeSince, clip, labelEvery, niceScale, runs } from "./core";
import { LineChart } from "./LineChart";
import { daysIn, YearCalendar, type DayKey } from "./YearCalendar";

/** docs/17 §4.6 (FR-UI-020..023). Synthetic numbers and names only. */

const LONG = "Venkata Naga Sai Lakshmi Narasimha Varaprasad Chowdary Bhimavarapu of Class XII-A";

beforeEach(() => {
  // jsdom has no layout: a 560 by 200 plot, so pointer places can be worked out.
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockReturnValue(new DOMRect(0, 0, 560, 200));
});
afterEach(() => {
  expect(intlErrors).toEqual([]);
});

const points = ["a", "b", "c"].map((id, index) => ({
  id,
  label: `${index + 1} Nov`,
  name: `0${index + 1}/11/2026`,
}));

describe("chart numbers (FR-UI-020)", () => {
  it("ticks are round, include zero and cover values below it", () => {
    expect(niceScale([0, 37, 92]).ticks).toEqual([0, 25, 50, 75, 100]);
    const below = niceScale([-1200, 4000]);
    expect(below.ticks).toContain(0);
    expect(below.min).toBeLessThanOrEqual(-1200);
    expect(below.max).toBeGreaterThanOrEqual(4000);
    expect(niceScale([])).toEqual({ min: 0, max: 1, ticks: [0, 1] });
    expect(niceScale([null, 0])).toEqual({ min: 0, max: 1, ticks: [0, 1] });
  });

  it("axis numbers use K, L and Cr", () => {
    expect([950, 45_000, 120_000, 999_999_999, -2500].map(axisNumber)).toEqual([
      "950",
      "45K",
      "1.2 L",
      "100 Cr",
      "−2.5K",
    ]);
  });

  it("labels thin out when they do not fit, and long ones are cut", () => {
    expect(labelEvery(5, 500, 6)).toBe(1);
    expect(labelEvery(31, 300, 6)).toBeGreaterThan(4);
    expect(clip("Half-yearly examination", 8)).toBe("Half-ye…");
    expect(clip("Unit 1", 8)).toBe("Unit 1");
  });

  it("a change needs two real numbers; nothing is said about a percentage of zero", () => {
    expect(changeSince(120, 100)).toEqual({ direction: "up", percent: 20 });
    expect(changeSince(50, 100)).toEqual({ direction: "down", percent: 50 });
    expect(changeSince(1001, 1000)).toEqual({ direction: "flat", percent: 0 });
    expect(changeSince(5, 0)).toBeNull();
    expect(changeSince(5, null)).toBeNull();
    expect(changeSince(null, 5)).toBeNull();
  });

  it("a gap breaks a line; it is never a dip to zero", () => {
    expect(runs([1, 2, null, 4])).toEqual([
      [
        [0, 1],
        [1, 2],
      ],
      [[3, 4]],
    ]);
  });
});

describe("BarChart (FR-UI-021)", () => {
  const net = {
    id: "net",
    label: "Net",
    values: [99_99_99_999, -500, null],
    texts: ["₹99,99,99,999.00", "-₹500.00", "Fewer than 5"],
  };

  it("is a figure named by its title with its summary, and the numbers are always in a table", async () => {
    const user = userEvent.setup();
    const { container } = renderWithIntl(
      <BarChart
        title={LONG}
        summary="Highest on 01/11/2026."
        pointHeader="Date"
        points={points}
        series={[net]}
      />,
    );
    const figure = screen.getByRole("figure", { name: LONG });
    expect(figure).toHaveTextContent("Highest on 01/11/2026.");
    const table = within(figure).getByRole("table", { name: LONG });
    expect(within(table).getByRole("cell", { name: "₹99,99,99,999.00" })).toBeInTheDocument();
    expect(within(table).getByRole("cell", { name: "Fewer than 5" })).toBeInTheDocument();
    // Out of sight on screen, printed on paper.
    expect(table.closest(".sr-only")).toHaveClass("print:not-sr-only");
    const toggle = screen.getByRole("button", { name: `Show as table: ${LONG}` });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    await user.tab();
    expect(toggle).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(screen.getByRole("button", { name: `Hide the table: ${LONG}` })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
    expect(screen.getByRole("table", { name: LONG }).closest(".sr-only")).toBeNull();
    // The drawing itself says nothing to a screen reader and takes no focus.
    expect(container.querySelector("[data-chart]")).toHaveAttribute("aria-hidden", "true");
  });

  it("draws values below zero, and nothing at all for a suppressed one", () => {
    const { container } = renderWithIntl(
      <BarChart title="Net" summary="." pointHeader="Date" points={points} series={[net]} />,
    );
    expect(container.querySelectorAll("[data-bar]")).toHaveLength(1);
    const { container: two } = renderWithIntl(
      <BarChart
        title="Net"
        summary="."
        pointHeader="Date"
        points={points}
        series={[{ ...net, values: [400, -500, null] }]}
      />,
    );
    expect(two.querySelectorAll("[data-bar]")).toHaveLength(2);
  });

  it("a tap shows the exact amount until Escape or a tap elsewhere", () => {
    const { container } = renderWithIntl(
      <BarChart title="Net" summary="." pointHeader="Date" points={points} series={[net]} />,
    );
    const plot = container.querySelector("[data-plot]") as Element;
    fireEvent.pointerDown(plot, { clientX: 20, clientY: 50, pointerType: "touch" });
    const readout = () => container.querySelector("[data-readout]");
    expect(readout()).toHaveTextContent("01/11/2026");
    expect(readout()).toHaveTextContent("₹99,99,99,999.00");
    fireEvent.pointerLeave(plot, { pointerType: "touch" });
    expect(readout()).not.toBeNull();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(readout()).toBeNull();
    fireEvent.pointerDown(plot, { clientX: 20, clientY: 50, pointerType: "touch" });
    fireEvent.pointerDown(document.body);
    expect(readout()).toBeNull();
  });

  it("two series get a key and print-only hatching; one has neither", () => {
    const { container } = renderWithIntl(
      <BarChart
        title="Two"
        summary="."
        pointHeader="Date"
        points={points}
        series={[
          { ...net, values: [1, 2, 3] },
          { ...net, id: "gross", label: "Gross", values: [2, 3, 4] },
        ]}
      />,
    );
    expect(container.querySelector("[data-legend]")).toHaveTextContent("NetGross");
    // Three bars and the key.
    expect(container.querySelectorAll(".chart-print")).toHaveLength(4);
  });

  it("nothing to draw says so, and loading keeps the room", () => {
    const { rerender } = renderWithIntl(
      <BarChart
        title="Net"
        summary="."
        pointHeader="Date"
        points={[]}
        series={[]}
        empty="No receipts in this period."
      />,
    );
    expect(screen.getByRole("figure", { name: "Net" })).toHaveTextContent(
      "No receipts in this period.",
    );
    expect(screen.queryByRole("table")).toBeNull();
    rerender(
      <NextIntlClientProvider locale="en" messages={messages.en}>
        <BarChart loading title="Net" summary="." pointHeader="Date" points={[]} series={[]} />
      </NextIntlClientProvider>,
    );
    expect(screen.getByRole("status")).toHaveTextContent("Loading Net…");
  });
});

describe("LineChart (FR-UI-022)", () => {
  it("breaks at a missing reading, keeps its dot and lists it in words", () => {
    const { container } = renderWithIntl(
      <LineChart
        title="Overall marks"
        summary="From 61% to 72%."
        pointHeader="Exam"
        range={[0, 100]}
        points={points}
        series={[
          {
            id: "p",
            label: "Overall",
            values: [61, null, 72],
            texts: ["61%", "No marks", "72%"],
          },
        ]}
      />,
    );
    expect(container.querySelectorAll("[data-line]")).toHaveLength(0);
    expect(container.querySelectorAll("[data-dot]")).toHaveLength(2);
    expect(screen.getByRole("cell", { name: "No marks" })).toBeInTheDocument();
  });

  it("a second line differs by dash, not only by colour", () => {
    const { container } = renderWithIntl(
      <LineChart
        title="Two"
        summary="."
        pointHeader="Exam"
        points={points}
        series={["a", "b"].map((id) => ({
          id,
          label: id,
          values: [1, 2, 3],
          texts: ["1", "2", "3"],
        }))}
      />,
    );
    const [first, second] = container.querySelectorAll("[data-line]");
    expect(first).not.toHaveAttribute("stroke-dasharray");
    expect(second).toHaveAttribute("stroke-dasharray");
  });
});

describe("YearCalendar (FR-UI-023)", () => {
  const keys: DayKey[] = [
    { id: "present", label: "Present", look: "quiet" },
    { id: "absent", label: "Absent", look: "strong", listDates: true },
  ];

  it("one row a month with its real days, and the dates someone asks about in the table", () => {
    const { container } = renderWithIntl(
      <YearCalendar
        title="Attendance"
        summary="2 days marked."
        months={["2026-11", "2026-12", "2027-01", "2027-02"]}
        keys={keys}
        days={{ "2026-11-04": "absent", "2026-11-23": "absent", "2026-12-01": "present" }}
      />,
    );
    expect(container.querySelectorAll("[data-day]")).toHaveLength(30 + 31 + 31 + 28);
    expect(container.querySelectorAll('[data-day="absent"]')).toHaveLength(2);
    expect(container.querySelectorAll('[data-day="none"]')).toHaveLength(117);
    const table = screen.getByRole("table", { name: "Attendance" });
    expect(within(table).getByRole("cell", { name: "November 2026" })).toBeInTheDocument();
    expect(within(table).getByRole("cell", { name: "2 (on 4, 23)" })).toBeInTheDocument();
    expect(daysIn("2028-02")).toBe(29);
  });

  it("no marks at all is an empty chart, not a grid of nothing", () => {
    renderWithIntl(
      <YearCalendar title="Attendance" summary="." months={["2026-11"]} keys={keys} days={{}} />,
    );
    expect(screen.getByRole("figure")).toHaveTextContent("Nothing to show yet.");
  });
});

describe("BarList (FR-UI-020)", () => {
  it("FR-DDA-313: 23 of 40 is a share of 57.5, not 57.4999…", () => {
    expect(sharesOf([23, 17])).toEqual([57.5, 42.5]);
  });

  it("is a table with shares; long names wrap and the largest fills the bar", () => {
    const { container } = renderWithIntl(
      <BarList
        caption="By mode"
        nameHeader="Mode"
        valueHeader="Net (₹)"
        share
        rows={[
          { id: "1", name: LONG, value: 300, text: "300.00" },
          { id: "2", name: "UPI", value: 100, text: "100.00" },
          { id: "3", name: "Cheque", value: 0, text: "0.00" },
        ]}
      />,
    );
    const table = screen.getByRole("table", { name: "By mode" });
    expect(within(table).getByRole("cell", { name: "75%" })).toBeInTheDocument();
    expect(
      [...container.querySelectorAll("[data-length]")].map((one) =>
        one.getAttribute("data-length"),
      ),
    ).toEqual(["100", "33"]);
  });

  it("a suppressed count draws no bar, and no share could give it away", () => {
    const { container } = renderWithIntl(
      <BarList
        caption="Follow-ups"
        nameHeader="Class"
        valueHeader="Students"
        share
        rows={[
          { id: "1", name: "IX", value: 40, text: "40" },
          { id: "2", name: "X", value: null, text: "Fewer than 5" },
        ]}
      />,
    );
    expect(screen.queryByText(/%/)).toBeNull();
    expect(container.querySelectorAll("[data-length]")).toHaveLength(1);
    expect(sharesOf([40, null])).toEqual([null, null]);
    expect(sharesOf([40, -5])).toEqual([null, null]);
    expect(sharesOf([0, 0])).toEqual([null, null]);
  });

  it("no rows says so", () => {
    renderWithIntl(<BarList caption="x" nameHeader="a" valueHeader="b" rows={[]} />);
    expect(screen.getByText("Nothing to show yet.")).toBeInTheDocument();
  });
});

describe("chart marks (FR-UI-020, SEC-010)", () => {
  it("server HTML carries no style attribute", () => {
    const html = renderToString(
      <NextIntlClientProvider locale="en" messages={messages.en} timeZone="Asia/Kolkata">
        <BarChart
          title="Net"
          summary="."
          pointHeader="Date"
          points={points}
          series={[{ id: "n", label: "Net", values: [1, 2, 3], texts: ["1", "2", "3"] }]}
        />
        <YearCalendar
          title="Year"
          summary="."
          months={["2026-11"]}
          keys={[{ id: "a", label: "Absent", look: "strong" }]}
          days={{ "2026-11-04": "a" }}
        />
      </NextIntlClientProvider>,
    );
    expect(html).toContain("<path");
    expect(html).not.toMatch(/\sstyle=/);
  });

  it("the four series colours pass the palette checks of the dataviz method", () => {
    // `validate_palette.js` (dataviz skill) passes these values: lightness band, chroma at
    // least 0.1, colour-blind separation at least 8, 3:1 on white (tokens.test.ts re-checks it).
    const css = readFileSync(
      resolve(dirname(fileURLToPath(import.meta.url)), "../../app/globals.css"),
      "utf8",
    );
    const chart = [1, 2, 3, 4].map((slot) => {
      const found = new RegExp(`--color-chart-${slot}: oklch\\(([\\d.]+) ([\\d.]+) ([\\d.]+)\\)`);
      return (found.exec(css) ?? []).slice(1).map(Number);
    });
    expect(chart).toEqual([
      [0.5, 0.13, 258],
      [0.62, 0.14, 65],
      [0.57, 0.103, 178],
      [0.5, 0.15, 295],
    ]);
  });
});
