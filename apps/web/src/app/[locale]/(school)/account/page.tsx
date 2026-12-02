import { AccountScreen } from "@/features/account/AccountScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("account.title"));

/** "Your account" (FR-ACC-039): every role, only their own. */
export default function AccountPage() {
  return <AccountScreen kind="staff" />;
}
