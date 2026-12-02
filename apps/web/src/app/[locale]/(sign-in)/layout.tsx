import type { ReactNode } from "react";
import { ClientMessages } from "@/i18n/ClientMessages";

/** Signing in (ADR-0080): no session, so no console around it; only its own texts (WP-04). */
export default function SignInLayout({ children }: { children: ReactNode }) {
  return <ClientMessages scope="signIn">{children}</ClientMessages>;
}
