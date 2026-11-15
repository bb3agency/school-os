import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import * as z from "@/lib/zod";
import { renderWithIntl } from "@/test/render";
import { ActionDialog } from "./ActionDialog";

/**
 * Focus return (NFR-A11Y-001, docs/17 §4): however the dialog closes (Cancel, the close
 * button, Escape, a successful submit), focus goes back to the element that opened it.
 */

const schema = z.object({});

function renderDialog(props: { triggerHidden?: boolean; triggerDisabled?: boolean } = {}) {
  return renderWithIntl(
    <>
      <button type="button">Before</button>
      <ActionDialog
        triggerLabel="Archive"
        title="Archive this record"
        confirmLabel="Confirm archive"
        schema={schema}
        submit={async () => ({})}
        {...props}
      />
    </>,
  );
}

function openWithKeyboard() {
  const trigger = screen.getByRole("button", { name: "Archive" });
  trigger.focus();
  fireEvent.click(trigger);
  return { trigger, dialog: screen.getByRole("dialog", { name: "Archive this record" }) };
}

describe("ActionDialog focus return", () => {
  it("returns focus to the trigger after Cancel", () => {
    renderDialog();
    const { trigger, dialog } = openWithKeyboard();
    act(() => {
      fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    });
    expect(dialog).not.toHaveAttribute("open");
    expect(trigger).toHaveFocus();
  });

  it("returns focus to the trigger after the close button", () => {
    renderDialog();
    const { trigger, dialog } = openWithKeyboard();
    act(() => {
      fireEvent.click(within(dialog).getByRole("button", { name: "Close" }));
    });
    expect(trigger).toHaveFocus();
  });

  it("returns focus to the trigger after Escape", () => {
    renderDialog();
    const { trigger, dialog } = openWithKeyboard();
    act(() => {
      fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });
    });
    expect(dialog).not.toHaveAttribute("open");
    expect(trigger).toHaveFocus();
  });

  it("returns focus to the trigger after a successful submit", async () => {
    renderDialog();
    const { trigger, dialog } = openWithKeyboard();
    fireEvent.click(within(dialog).getByRole("button", { name: "Confirm archive" }));
    await waitFor(() => expect(dialog).not.toHaveAttribute("open"));
    expect(trigger).toHaveFocus();
  });

  it("focuses the trigger even when the click did not focus it (Safari, mouse)", () => {
    renderDialog();
    // A mouse click on a button does not focus it in every browser: the native dialog would
    // then return focus to the page body.
    const trigger = screen.getByRole("button", { name: "Archive" });
    fireEvent.click(trigger);
    const dialog = screen.getByRole("dialog", { name: "Archive this record" });
    act(() => {
      fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    });
    expect(trigger).toHaveFocus();
  });

  it("falls back to the element focused at opening when the trigger became disabled", () => {
    function Host() {
      const [done, setDone] = useState(false);
      return (
        <>
          <button type="button" onClick={() => setDone(true)}>
            Mark done
          </button>
          <ActionDialog
            {...(done ? { open: true } : {})}
            triggerLabel="Archive"
            triggerDisabled={done}
            title="Archive this record"
            confirmLabel="Confirm archive"
            schema={schema}
            submit={async () => ({})}
          />
        </>
      );
    }
    renderWithIntl(<Host />);
    const opener = screen.getByRole("button", { name: "Mark done" });
    opener.focus();
    fireEvent.click(opener);
    const dialog = screen.getByRole("dialog", { name: "Archive this record" });
    expect(dialog).toHaveAttribute("open");
    expect(screen.getByRole("button", { name: "Archive" })).toBeDisabled();
    act(() => {
      fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    });
    expect(opener).toHaveFocus();
  });
});
