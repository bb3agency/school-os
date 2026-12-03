import { SignInShell } from "@/features/sign-in/SignInShell";
import { SupportSignIn } from "@/features/sign-in/SupportSignIn";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("signIn.support.title"));

/**
 * Break-glass, on the school's own host (ADR-0080 decision 11): the signed hand-over is in the
 * address's fragment, which the browser never sends by itself.
 */
export default function SupportSignInPage() {
  return (
    <SignInShell realm="operator">
      <SupportSignIn />
    </SignInShell>
  );
}
