import { describe, expect, it } from "vitest";
import { messages, renderWithIntl } from "@/test/render";
import { LoadMore } from "./LoadMore";
import { Pagination } from "./Pagination";

const noop = () => undefined;
/** What the printer gets of a container: nothing under `data-print="hide"`. */
function printed(container: HTMLElement): string {
  const copy = container.cloneNode(true) as HTMLElement;
  copy.querySelectorAll('[data-print="hide"]').forEach((node) => node.remove());
  return copy.textContent ?? "";
}

describe("a list printed with the browser (FR-DDA-190)", () => {
  it("FR-DDA-190: a page of a longer table says on paper that it is not the whole list", () => {
    const page = (hasPrevious: boolean, hasNext: boolean) => {
      const { container, unmount } = renderWithIntl(
        <Pagination
          from={1}
          to={50}
          hasPrevious={hasPrevious}
          hasNext={hasNext}
          onPrevious={noop}
          onNext={noop}
        />,
      );
      const text = printed(container);
      unmount();
      return text;
    };
    const warning = "This printout has rows 1 to 50 only. It is not the whole list.";
    expect(page(false, true)).toBe(warning);
    expect(page(true, false)).toBe(warning);
    // The whole list on one page: nothing to add.
    expect(page(false, false)).toBe("");
  });

  it("FR-DDA-190: a list with 'Show more' still to press says so on paper", () => {
    const more = renderWithIntl(<LoadMore shown={50} hasMore loading={false} onMore={noop} />);
    expect(printed(more.container)).toBe(
      "This printout has the first 50 only. It is not the whole list.",
    );
    expect(messages.en.ui.loadMore.printPartial).toBeDefined();
    more.unmount();
    const all = renderWithIntl(
      <LoadMore shown={50} hasMore={false} loading={false} onMore={noop} />,
    );
    expect(printed(all.container)).toBe("");
  });
});
