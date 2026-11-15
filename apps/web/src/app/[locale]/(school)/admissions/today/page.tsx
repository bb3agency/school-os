import { RegisterScreen } from "@/features/admissions/RegisterScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("admissions.todayTitle"));

/** ADR-0061 (FR-ENQ-019): follow-ups due today and overdue. */
export default function AdmissionsTodayPage() {
  return <RegisterScreen view="today" />;
}
