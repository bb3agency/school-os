import type { components } from "@schoolos/api-client";

/**
 * Tasks by their day. Apart from `data.ts`, so the home page does not carry the forms and notices of
 * the whole feature (NFR-PERF-030).
 */
export type Task = components["schemas"]["TaskOut"];

/** Query-key root of every task list: giving or finishing one refreshes them all. */
export const TASKS_KEY = ["staff", "tasks"] as const;

/** Today in India (IST), as `YYYY-MM-DD`, for due and overdue labels. */
export function todayIst(now: Date = new Date()): string {
  const ist = new Date(now.getTime() + 330 * 60_000);
  return ist.toISOString().slice(0, 10);
}

export type DueState = "overdue" | "today" | "soon" | "later" | "closed";

/** How urgent a task is: overdue, due today, due within 2 days, later (closed = done/cancelled). */
export function dueState(
  task: Pick<Task, "due_on" | "status">,
  today: string = todayIst(),
): DueState {
  if (task.status === "done" || task.status === "cancelled") return "closed";
  if (task.due_on < today) return "overdue";
  if (task.due_on === today) return "today";
  const days = (Date.parse(task.due_on) - Date.parse(today)) / 86_400_000;
  return days <= 2 ? "soon" : "later";
}
