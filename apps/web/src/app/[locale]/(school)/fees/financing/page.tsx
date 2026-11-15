import { FinancingScreen } from "@/features/fees/FinancingScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("fees.financing.title"));

/** ADR-0063 (FR-FEE-160..179): settlements of fee financing partners, review and report. */
export default function FeeFinancingPage() {
  return <FinancingScreen />;
}
