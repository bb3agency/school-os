import "server-only";
import { isLoopbackHost } from "@/server/config";

type Env = Readonly<Record<string, string | undefined>>;

/**
 * The UI reference page exists only under `next dev` (`next build` and `next start`
 * use production) and only while the app itself is served from this computer. Otherwise it is a
 * 404, and nothing links to it.
 */
export function isDevUiEnabled(env: Env = process.env): boolean {
  if (env.NODE_ENV !== "development") return false;
  try {
    return isLoopbackHost(new URL(env.APP_BASE_URL ?? "").hostname);
  } catch {
    return false;
  }
}
