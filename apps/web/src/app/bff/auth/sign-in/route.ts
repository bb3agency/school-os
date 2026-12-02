import { handleSignIn } from "@/server/auth/sign-in";
import { withRuntime } from "@/server/bff/route";

/** Name and password (FR-ACC-030). */
export const dynamic = "force-dynamic";

export const POST = withRuntime(handleSignIn);
