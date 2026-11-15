import { FinancingSettingsScreen } from "@/features/fees/FinancingSettingsScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("fees.financing.settings.title"));

/** ADR-0063 (FR-FEE-160..162): the school's switch for fee financing and its partners. */
export default function FeeFinancingSettingsPage() {
  return <FinancingSettingsScreen />;
}
