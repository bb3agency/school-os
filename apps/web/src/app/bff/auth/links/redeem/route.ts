import { handleLinkRedeem } from "@/server/auth/sign-in";
import { withRuntime } from "@/server/bff/route";

/** Use a set-up, reset or e-mail link, once (FR-ACC-038). */
export const dynamic = "force-dynamic";

export const POST = withRuntime(handleLinkRedeem);
