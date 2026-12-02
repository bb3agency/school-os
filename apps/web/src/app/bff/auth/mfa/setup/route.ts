import { handleMfaSetup } from "@/server/auth/sign-in";
import { withRuntime } from "@/server/bff/route";

/** Two-step set-up during sign-in: the QR and the key (FR-ACC-034). */
export const dynamic = "force-dynamic";

export const POST = withRuntime(handleMfaSetup);
