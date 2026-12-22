import "server-only";
import { nextFromReferer } from "@/server/auth/redirect";
import { negotiateLanguage } from "./upstream";

/**
 * FR-DDA-186: print views and downloads under /bff/api/v1/* open as pages of their own (a new
 * tab). When one is refused (the session ended, "confirm it's you" ran out, no access, the server
 * did not answer), the person saw the API's problem+json as raw text. The same answer, with the
 * same status and headers, is shown as a short page that says what to do.
 *
 * The page has no `<style>` on purpose: `printPage` (lib/print-page.ts) prints a window only when
 * its page has one, so an error is shown and never printed.
 */

interface ShownProblem {
  title?: unknown;
  detail?: unknown;
  code?: unknown;
  login_url?: unknown;
  step_up_url?: unknown;
}

const ESCAPES: Record<string, string> = {
  "&": "&amp;",
  "<": "&lt;",
  ">": "&gt;",
  '"': "&quot;",
  "'": "&#39;",
};

const escape = (text: string) => text.replace(/[&<>"']/g, (character) => ESCAPES[character] ?? "");

/** A path of our own site ("/x"), never another host. */
const ownPath = (value: unknown): string | null =>
  typeof value === "string" && /^\/(?![/\\])/.test(value) ? value : null;

/** The one thing to press. */
function nextStep(
  request: Request,
  status: number,
  problem: ShownProblem,
  appOrigin: string,
): { href: string; label: string } {
  const login = ownPath(problem.login_url);
  if (status === 401 && login) {
    const kind = login.startsWith("/bff/auth/platform/") ? "operator" : "staff";
    const next = nextFromReferer(request.headers.get("referer"), appOrigin, kind);
    return {
      href: login.startsWith("/bff/") ? `${login}?next=${encodeURIComponent(next)}` : login,
      label: "Sign in again",
    };
  }
  const stepUp = ownPath(problem.step_up_url);
  if (stepUp) return { href: stepUp, label: "Confirm it's you" };
  if (status >= 500 || status === 429) {
    const url = new URL(request.url);
    return { href: `${url.pathname}${url.search}`, label: "Try again" };
  }
  return { href: "/", label: "Go to the home page" };
}

export async function problemAsPage(
  request: Request,
  response: Response,
  appOrigin: string,
): Promise<Response> {
  if (
    response.status < 400 ||
    request.headers.get("sec-fetch-dest") !== "document" ||
    !(response.headers.get("content-type") ?? "").startsWith("application/problem+json")
  ) {
    return response;
  }
  const problem = (await response
    .clone()
    .json()
    .catch(() => null)) as ShownProblem | null;
  if (!problem) return response;
  const title = typeof problem.title === "string" ? problem.title : "Something went wrong";
  const detail = typeof problem.detail === "string" ? problem.detail : "";
  const step = nextStep(request, response.status, problem, appOrigin);
  const lang = negotiateLanguage(request.headers.get("accept-language"));
  const html = `<!doctype html>
<html lang="${lang}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${escape(title)}</title>
</head>
<body>
<main>
<h1>${escape(title)}</h1>
${detail ? `<p>${escape(detail)}</p>\n` : ""}<p><a href="${escape(step.href)}">${escape(step.label)}</a></p>
<p>Nothing was printed or downloaded. You can close this tab.</p>
</main>
</body>
</html>
`;
  const headers = new Headers(response.headers);
  headers.set("content-type", "text/html; charset=utf-8");
  headers.delete("content-length");
  return new Response(html, { status: response.status, headers });
}
