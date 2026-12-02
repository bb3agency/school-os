import { useQuery } from "@tanstack/react-query";
import { act, fireEvent, renderHook, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import * as z from "@/lib/zod";
import { ApiError } from "@/lib/bff/query";
import { renderWithIntl } from "@/test/render";
import { useApiForm, useIntentKey } from "./forms";

/** Let the submit promise and its finally() run. */
const settle = () =>
  act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });

const schema = z.object({ name: z.string().min(1) });

function NameForm({
  submit,
}: {
  submit: (data: { name: string }, idempotencyKey: string) => Promise<unknown>;
}) {
  const form = useApiForm({ schema, submit });
  return (
    <form onSubmit={form.onSubmit} aria-label="Name form">
      <label htmlFor="name">Name</label>
      <input id="name" name="name" defaultValue="Ravi" />
      <button type="submit">Save</button>
    </form>
  );
}

describe("useApiForm Idempotency-Key and double submit (docs/09 §2)", () => {
  it("a second submit while the first is running is ignored", async () => {
    let finish: (value: unknown) => void = () => {};
    const submit = vi.fn(() => new Promise((resolve) => (finish = resolve)));
    renderWithIntl(<NameForm submit={submit} />);
    const form = screen.getByRole("form", { name: "Name form" });
    fireEvent.submit(form);
    fireEvent.submit(form);
    expect(submit).toHaveBeenCalledTimes(1);
    finish({});
    await settle();
    fireEvent.submit(form);
    expect(submit).toHaveBeenCalledTimes(2);
  });

  it("retrying the same values after a server error reuses the key", async () => {
    const submit = vi
      .fn<(data: { name: string }, key: string) => Promise<unknown>>()
      .mockRejectedValueOnce(new ApiError(503, "service_unavailable"))
      .mockResolvedValueOnce({});
    renderWithIntl(<NameForm submit={submit} />);
    const form = screen.getByRole("form", { name: "Name form" });
    fireEvent.submit(form);
    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    await settle();
    fireEvent.submit(form);
    await waitFor(() => expect(submit).toHaveBeenCalledTimes(2));
    expect(submit.mock.calls[1]?.[1]).toBe(submit.mock.calls[0]?.[1]);
  });

  it("changed values after a server error get a new key (no idempotency_key_reused)", async () => {
    const submit = vi
      .fn<(data: { name: string }, key: string) => Promise<unknown>>()
      .mockRejectedValueOnce(new ApiError(503, "service_unavailable"))
      .mockResolvedValueOnce({});
    renderWithIntl(<NameForm submit={submit} />);
    const form = screen.getByRole("form", { name: "Name form" });
    fireEvent.submit(form);
    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    await settle();
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Ravi Kumar" } });
    fireEvent.submit(form);
    await waitFor(() => expect(submit).toHaveBeenCalledTimes(2));
    expect(submit.mock.calls[1]?.[0]).toEqual({ name: "Ravi Kumar" });
    expect(submit.mock.calls[1]?.[1]).not.toBe(submit.mock.calls[0]?.[1]);
  });
});

describe("409 idempotency_in_progress keeps the key (docs/09 §2)", () => {
  it("useApiForm: a retry while the first try still runs reuses its key, never a new one", async () => {
    const submit = vi
      .fn<(data: { name: string }, key: string) => Promise<unknown>>()
      .mockRejectedValueOnce(new ApiError(502, "bad_gateway"))
      .mockRejectedValueOnce(new ApiError(409, "idempotency_in_progress"))
      .mockResolvedValueOnce({});
    renderWithIntl(<NameForm submit={submit} />);
    const form = screen.getByRole("form", { name: "Name form" });
    for (let attempt = 1; attempt <= 3; attempt += 1) {
      fireEvent.submit(form);
      await waitFor(() => expect(submit).toHaveBeenCalledTimes(attempt));
      await settle();
    }
    const keys = submit.mock.calls.map((call) => call[1]);
    expect(new Set(keys).size).toBe(1);
  });

  it("useIntentKey: the same", () => {
    const { result } = renderHook(() => useIntentKey());
    const intent = result.current;
    const first = intent.next({ title: "Fee report" });
    intent.failed(new ApiError(409, "idempotency_in_progress"));
    expect(intent.next({ title: "Fee report" })).toBe(first);
    intent.failed(new ApiError(409, "conflict"));
    expect(intent.next({ title: "Fee report" })).not.toBe(first);
  });
});

describe("useIntentKey (WD-02, docs/09 §2)", () => {
  it("keeps the key for a retry of the same values; success, a 4xx or a change start afresh", () => {
    const { result } = renderHook(() => useIntentKey());
    const intent = result.current;
    const first = intent.next({ title: "Fee report" });
    intent.failed(new ApiError(502, "bad_gateway"));
    expect(intent.next({ title: "Fee report" })).toBe(first);
    intent.failed(new TypeError("Failed to fetch"));
    expect(intent.next({ title: "Fee report" })).toBe(first);
    const changed = intent.next({ title: "Fee report for October" });
    expect(changed).not.toBe(first);
    intent.failed(new ApiError(422, "validation_error"));
    const afterRefusal = intent.next({ title: "Fee report for October" });
    expect(afterRefusal).not.toBe(changed);
    intent.succeeded();
    expect(intent.next({ title: "Fee report for October" })).not.toBe(afterRefusal);
  });
});

describe("an answer lost after the school saved (FR-PHN-004)", () => {
  function ListAndForm({ read, submit }: { read: () => string; submit: () => Promise<unknown> }) {
    const list = useQuery({ queryKey: ["list"], queryFn: () => Promise.resolve(read()) });
    const form = useApiForm({ schema, submit, invalidate: [["list"]] });
    return (
      <form onSubmit={form.onSubmit} aria-label="Name form">
        <input name="name" defaultValue="Ravi" aria-label="Name" />
        <p>{list.data}</p>
      </form>
    );
  }

  it("reads the page again after a lost answer, not after a refusal", async () => {
    let state = "waiting";
    const read = vi.fn(() => state);
    const submit = vi
      .fn<() => Promise<unknown>>()
      .mockRejectedValueOnce(new ApiError(409, "request_not_pending"))
      .mockImplementationOnce(() => {
        state = "approved";
        return Promise.reject(new TypeError("Failed to fetch"));
      });
    renderWithIntl(<ListAndForm read={read} submit={submit} />);
    const form = screen.getByRole("form", { name: "Name form" });
    expect(await screen.findByText("waiting")).toBeInTheDocument();
    fireEvent.submit(form);
    await settle();
    expect(read).toHaveBeenCalledTimes(1);
    fireEvent.submit(form);
    expect(await screen.findByText("approved")).toBeInTheDocument();
    expect(submit).toHaveBeenCalledTimes(2);
  });
});
