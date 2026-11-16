/**
 * Window event: "New chat" was chosen (sidebar, shortcut); the new-chat view resets.
 *
 * In a module of its own so the sidebar's Ask sub-list (AskRecents, in every console page's
 * shell) does not pull the chat controller, the answer parser and zod into the first-load
 * JavaScript of every route (NFR-PERF-031, docs/perf/web-budgets.md).
 */
export const NEW_CHAT_EVENT = "sos:ask-new-chat";
