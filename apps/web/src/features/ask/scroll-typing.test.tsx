import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, expect, test, vi } from "vitest";
import { useStickToBottom } from "./scroll";

function Chat() {
  const stick = useStickToBottom(null, "typing-test", true);
  return (
    <>
      <textarea aria-label="Question" />
      <p>{stick.pinned ? "following" : "left alone"}</p>
    </>
  );
}

beforeEach(() => {
  // A long page, read far from its end.
  vi.spyOn(document.documentElement, "scrollHeight", "get").mockReturnValue(5000);
  vi.spyOn(window, "scrollTo").mockImplementation(() => undefined);
});

/** The page moves a moment after the key (our own scrolling is told apart by time). */
function scrolledAfter(press: () => void) {
  const now = vi.spyOn(performance, "now");
  now.mockReturnValue(10_000);
  act(press);
  now.mockReturnValue(10_200);
  act(() => {
    fireEvent.scroll(window);
  });
  now.mockRestore();
}

test("FR-UI-098: a space typed in the question box never stops the page following the answer", () => {
  render(<Chat />);
  scrolledAfter(() => {
    fireEvent.keyDown(screen.getByLabelText("Question"), { key: " " });
  });
  expect(screen.getByText("following")).toBeInTheDocument();
});

test("a space or Page Up pressed to read further up does", () => {
  const { unmount } = render(<Chat />);
  scrolledAfter(() => {
    fireEvent.keyDown(document.body, { key: " " });
  });
  expect(screen.getByText("left alone")).toBeInTheDocument();
  unmount();
  render(<Chat />);
  scrolledAfter(() => {
    fireEvent.keyDown(screen.getByLabelText("Question"), { key: "PageUp" });
  });
  expect(screen.getByText("left alone")).toBeInTheDocument();
});
