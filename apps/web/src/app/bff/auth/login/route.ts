import { handleLogin } from "@/server/auth/handlers";
import { withRuntime } from "@/server/bff/route";

/** Every staff "sign in" link: on to /sign-in, or straight on when signed in (FR-ACC-032). */
export const dynamic = "force-dynamic";

export const GET = withRuntime((request, runtime) => handleLogin(request, runtime, "staff"));
