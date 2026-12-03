import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { render, screen } from "@testing-library/react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderWithIntl } from "@/test/render";
import { IconTile } from "./IconTile";
import { LinkPending } from "./LinkPending";
import { LoadingState } from "./LoadingState";
import { Milestone } from "./Milestone";
import { SaveBar } from "./SaveBar";
import { SegmentedControl } from "./SegmentedControl";

/** The shared pieces of the app's feel (docs/17 §3.6, §4, §5.5; FR-UI-043..049, NFR-A11Y-001). */

const link = vi.hoisted(() => ({ pending: false }));
vi.mock("next/link", async (importOriginal) => ({
  ...(await importOriginal<object>()),
  useLinkStatus: () => link,
}));
beforeEach(() => {
  link.pending = false;
});

const css = readFileSync(
  resolve(dirname(fileURLToPath(import.meta.url)), "../../app/globals.css"),
  "utf8",
);

describe("Milestone (FR-UI-047)", () => {
  it("just happened: announced, the tick plays, the words are there at once", () => {
    render(
      <Milestone title="This day is closed" celebrate actions={<button>Print</button>}>
        31 receipts
      </Milestone>,
    );
    const status = screen.getByRole("status");
    expect(status).toHaveAttribute("data-celebrate");
    expect(status).toHaveTextContent("This day is closed31 receipts");
    expect(screen.getByRole("button", { name: "Print" })).toBeVisible();
    // The picture says nothing of its own.
    expect(status.querySelector("svg")?.parentElement).toHaveAttribute("aria-hidden", "true");
  });

  it("finished earlier: the same words, no announcement, nothing plays", () => {
    const { container } = render(<Milestone title="This day is closed" />);
    expect(screen.queryByRole("status")).toBeNull();
    expect(container.querySelector("[data-celebrate]")).toBeNull();
  });
});

describe("LinkPending (FR-UI-043)", () => {
  it("shows nothing until a navigation is on its way, and then only a decoration", () => {
    const { container, rerender } = render(<LinkPending className="bar" />);
    expect(container).toBeEmptyDOMElement();
    link.pending = true;
    rerender(<LinkPending className="bar" />);
    expect(container.firstElementChild).toHaveClass("link-pending", "bar");
    expect(container.firstElementChild).toHaveAttribute("aria-hidden", "true");
  });
});

describe("IconTile (FR-UI-048)", () => {
  it("is a decoration whose colour says how a thing stands", () => {
    const { container } = render(<IconTile icon="shieldCheck" tone="danger" />);
    expect(container.firstElementChild).toHaveAttribute("aria-hidden", "true");
    expect(container.firstElementChild).toHaveAttribute("data-tone", "danger");
    expect(container.textContent).toBe("");
  });
});

describe("skeletons of the shape that follows (FR-UI-045)", () => {
  it("table: one status, a header strip and rows of the table's own row height", () => {
    const { container } = render(<LoadingState label="Loading" variant="table" rows={4} />);
    expect(screen.getByRole("status")).toHaveTextContent("Loading");
    const rows = container.querySelectorAll(".h-\\[var\\(--row-height\\)\\]");
    expect(rows).toHaveLength(4);
    rows.forEach((row) => expect(row).toHaveAttribute("aria-hidden", "true"));
  });

  it("text: as many lines as asked, each the height of small text", () => {
    const { container } = render(<LoadingState label="Loading" variant="text" rows={2} />);
    expect(container.querySelectorAll(".skeleton.h-4")).toHaveLength(2);
  });
});

describe("SaveBar (FR-UI-046)", () => {
  it("ticks beside the words when something was saved, not before", () => {
    const first = renderWithIntl(<SaveBar dirty>{null}</SaveBar>);
    expect(first.container.querySelector(".saved-tick")).toBeNull();
    first.unmount();
    const { container } = renderWithIntl(
      <SaveBar dirty={false} savedLabel="Saved">
        {null}
      </SaveBar>,
    );
    expect(screen.getByRole("status")).toHaveTextContent("Saved");
    expect(container.querySelector(".saved-tick")).not.toBeNull();
  });
});

describe("the CSS of it (FR-UI-040, FR-UI-049)", () => {
  const feel = css.slice(
    css.indexOf("The feel of the app (docs/17 §5.5"),
    css.indexOf("Console motion (docs/17 §5.5)."),
  );

  it("moves only behind prefers-reduced-motion: no-preference", () => {
    const gate = feel.indexOf("@media (prefers-reduced-motion: no-preference)");
    expect(gate).toBeGreaterThan(-1);
    for (const name of ["link-breathe", "tick-in", "ring-out"]) {
      expect(feel.indexOf(`${name} `), name).toBeGreaterThan(gate);
    }
    expect(feel.slice(0, gate)).not.toMatch(/transition:/);
  });

  it("its keyframes use transform and opacity only", () => {
    for (const [, body] of feel.matchAll(/@keyframes [\w-]+ \{([\s\S]*?)\n\}/g)) {
      for (const [, property] of (body as string).matchAll(/^\s+([a-z-]+):/gm)) {
        expect(["transform", "opacity"]).toContain(property);
      }
    }
  });

  it("a card link lifts with the opacity of a layer, never by animating a shadow", () => {
    expect(feel).toMatch(/\.card-link::before \{\s*transition: opacity/);
    expect(feel).not.toMatch(/transition:[^;]*box-shadow/);
    // The keyboard ring goes round the whole card.
    expect(feel).toMatch(/\.card-link a:focus-visible::after \{\s*outline: 3px solid/);
  });

  it("print drops the edge shades and the press layers", () => {
    const print = css.slice(css.indexOf("@media print"));
    expect(print).toMatch(/\.table-scroll \{\s*background-image: none;/);
    expect(print).toMatch(/\.card-link a::after,\s*\.link-pending \{\s*display: none;/);
  });

  it("the server's HTML holds no style attribute (SEC-010)", () => {
    const html = renderToStaticMarkup(
      <>
        <Milestone title="Closed" celebrate />
        <IconTile icon="check" />
        <LoadingState label="Loading" variant="table" />
        <SegmentedControl legend="Show" options={[{ value: "a", label: "A" }]} />
      </>,
    );
    expect(html).not.toMatch(/\sstyle=/);
  });
});
