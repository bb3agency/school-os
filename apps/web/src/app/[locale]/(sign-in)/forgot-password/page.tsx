import { ForgotPasswordForm } from "@/features/sign-in/forms";
import { SignInShell } from "@/features/sign-in/SignInShell";
import { pageMetadata } from "@/lib/metadata";
import { platformEnabled } from "@/server/session/rsc";

export const generateMetadata = pageMetadata((t) => t("signIn.forgot.title"));

type Props = { searchParams: Promise<Record<string, string | string[] | undefined>> };

/** Ask for a reset link, staff or operator (`?kind=operator`) (FR-ACC-037). */
export default async function ForgotPasswordPage({ searchParams }: Props) {
  const operator = (await searchParams).kind === "operator" && platformEnabled();
  const realm = operator ? "operator" : "staff";
  return (
    <SignInShell realm={realm}>
      <ForgotPasswordForm realm={realm} />
    </SignInShell>
  );
}
