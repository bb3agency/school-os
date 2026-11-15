import { RegisterScreen } from "@/features/admissions/RegisterScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("admissions.title"));

/** ADR-0061 (FR-ENQ-002, FR-ENQ-011): the enquiry register with fast entry. */
export default function AdmissionsPage() {
  return <RegisterScreen />;
}
