import { AutopayScreen } from "@/features/fees/AutopayScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("fees.autopay.title"));

/** ADR-0064 (FR-FEE-180..199): UPI Autopay switches and mandates. */
export default function AutopayPage() {
  return <AutopayScreen />;
}
