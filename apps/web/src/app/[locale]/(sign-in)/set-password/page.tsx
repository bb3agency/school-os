import { SetPassword } from "@/features/sign-in/SetPassword";
import { SignInShell } from "@/features/sign-in/SignInShell";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("signIn.link.title"));

/**
 * Where set-up, reset and e-mail links lead (FR-ACC-038). The link's token is in the address's
 * fragment, which the browser never sends: only the page itself can read it.
 */
export default function SetPasswordPage() {
  return (
    <SignInShell realm="staff">
      <SetPassword />
    </SignInShell>
  );
}
