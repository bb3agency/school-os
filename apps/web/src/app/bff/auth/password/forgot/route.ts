import { handleForgotPassword } from "@/server/auth/sign-in";
import { withRuntime } from "@/server/bff/route";

/** Ask for a reset link; always the same answer (FR-ACC-037). */
export const dynamic = "force-dynamic";

export const POST = withRuntime(handleForgotPassword);
