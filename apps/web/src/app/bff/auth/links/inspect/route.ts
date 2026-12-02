import { handleLinkInspect } from "@/server/auth/sign-in";
import { withRuntime } from "@/server/bff/route";

/** What a set-up, reset or e-mail link is for (FR-ACC-038). */
export const dynamic = "force-dynamic";

export const POST = withRuntime(handleLinkInspect);
