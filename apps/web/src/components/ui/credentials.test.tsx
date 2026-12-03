import { act, fireEvent, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { useState } from "react";
import { hydrateRoot } from "react-dom/client";
import { renderToString } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { intlErrors, messages, renderWithIntl } from "@/test/render";
import { CodeInput } from "./CodeInput";
import { passwordAdvice, PasswordInput } from "./PasswordInput";

/** PasswordInput and CodeInput (docs/17 §4.4; FR-ACC-030, FR-ACC-033, FR-ACC-035). */

const noSubmit = vi.fn((event: React.FormEvent) => event.preventDefault());

describe("PasswordInput", () => {
  const render = (props: Partial<React.ComponentProps<typeof PasswordInput>> = {}) =>
    renderWithIntl(
      <form onSubmit={noSubmit}>
        <PasswordInput label="New password" name="pw" autoComplete="new-password" {...props} />
        <button type="submit">Send</button>
      </form>,
    );
  const box = () => screen.getByLabelText<HTMLInputElement>("New password");

  it("shows and hides, keeps the caret, and says what happened", async () => {
    render();
    await userEvent.type(box(), "four words");
    box().setSelectionRange(4, 4);
    await userEvent.click(screen.getByRole("button", { name: "Show password" }));
    expect(box()).toHaveAttribute("type", "text");
    expect(box().selectionStart).toBe(4);
    expect(box()).toHaveFocus();
    expect(screen.getByRole("status")).toHaveTextContent("Your password is visible.");
    expect(box()).toHaveAttribute("autocomplete", "new-password");
    await userEvent.click(screen.getByRole("button", { name: "Hide password" }));
    expect(box()).toHaveAttribute("type", "password");
    expect(intlErrors).toEqual([]);
  });

  it("sending the form hides a shown password", async () => {
    render();
    await userEvent.type(box(), "four words");
    await userEvent.click(screen.getByRole("button", { name: "Show password" }));
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(box()).toHaveAttribute("type", "password");
  });

  it("never offers the text to spell check or auto-correct", () => {
    render();
    expect(box()).toHaveAttribute("spellcheck", "false");
    expect(box()).toHaveAttribute("autocorrect", "off");
    expect(box()).toHaveAttribute("autocapitalize", "none");
  });

  it("says that Caps Lock is on, only while it is", () => {
    render();
    const key = (on: boolean) =>
      fireEvent.keyDown(box(), {
        key: "A",
        getModifierState: undefined,
        modifierCapsLock: on,
      });
    key(true);
    expect(screen.getByText("Caps Lock is on.")).toBeVisible();
    key(false);
    expect(screen.queryByText("Caps Lock is on.")).toBeNull();
  });

  it.each([
    ["", null],
    ["short", { key: "more", count: 7 }],
    ["తెలుగు", { key: "more", count: 6 }],
    ["123456789012", { key: "digits" }],
    ["aaaaaabbbbbb", { key: "repeats" }],
    ["river lamp seven", { key: "good" }],
  ])("advises on %s", (value, advice) => {
    expect(passwordAdvice(value)).toEqual(advice);
  });

  it("shows the advice for a new password, read with the field and not shouted at each key", async () => {
    render({ advice: true, hint: "Rules" });
    await userEvent.type(box(), "river");
    const line = screen.getByText("7 more characters to go.");
    expect(box()).toHaveAccessibleDescription(/Rules 7 more characters to go\./);
    expect(line).not.toHaveAttribute("role");
    await userEvent.type(box(), " lamp seven");
    expect(screen.getByText("Long enough.")).toBeVisible();
  });
});

describe("CodeInput", () => {
  const submit = vi.fn((event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    sent.push(String(new FormData(event.currentTarget).get("code")));
  });
  let sent: string[] = [];
  function Tree() {
    const [error, setError] = useState<string>();
    return (
      <form onSubmit={submit}>
        <CodeInput label="Six-digit code" error={error} />
        <button type="button" onClick={() => setError("That code is not right.")}>
          Refuse
        </button>
      </form>
    );
  }
  const tree = () => <Tree />;
  const box = () => screen.getByLabelText("Six-digit code");

  it("is one field for a phone's code, a password manager and a screen reader", () => {
    renderWithIntl(tree());
    expect(screen.getAllByRole("textbox")).toHaveLength(1);
    expect(box()).toHaveAttribute("autocomplete", "one-time-code");
    expect(box()).toHaveAttribute("inputmode", "numeric");
    expect(box()).toHaveAccessibleDescription(/when you type the last digit/);
  });

  it("sends a code that was typed before the scripts arrived", async () => {
    sent = [];
    const page = (
      <NextIntlClientProvider locale="en" messages={messages.englishOnly} timeZone="Asia/Kolkata">
        {tree()}
      </NextIntlClientProvider>
    );
    const box = document.createElement("div");
    document.body.append(box);
    box.innerHTML = renderToString(page);
    const early = box.querySelector<HTMLInputElement>('input[name="code"]');
    if (early) early.value = "246810";
    const root = await act(async () => hydrateRoot(box, page));
    expect(sent).toEqual(["246810"]);
    expect(box.querySelectorAll("[data-filled]")).toHaveLength(6);
    await act(async () => root.unmount());
    box.remove();
  });

  it("takes digits only, and sends once when the sixth is in", async () => {
    sent = [];
    renderWithIntl(tree());
    await userEvent.type(box(), "24x6 81");
    expect(box()).toHaveValue("24681");
    expect(sent).toEqual([]);
    await userEvent.type(box(), "09");
    expect(box()).toHaveValue("246810");
    expect(sent).toEqual(["246810"]);
    // Corrected: sent again when it is full again.
    await userEvent.type(box(), "{Backspace}1");
    expect(sent).toEqual(["246810", "246811"]);
  });

  it("a pasted code replaces what was there, spaces and all", async () => {
    sent = [];
    renderWithIntl(tree());
    await userEvent.type(box(), "99");
    await userEvent.paste("246 810");
    expect(sent).toEqual(["246810"]);
  });

  it("a refused code is cleared and the field keeps the focus", async () => {
    sent = [];
    renderWithIntl(tree());
    await userEvent.type(box(), "111111");
    await userEvent.click(screen.getByRole("button", { name: "Refuse" }));
    expect(box()).toHaveValue("");
    expect(box()).toHaveFocus();
    expect(box()).toHaveAttribute("aria-invalid", "true");
    await userEvent.type(box(), "222222");
    expect(sent).toEqual(["111111", "222222"]);
  });
});
