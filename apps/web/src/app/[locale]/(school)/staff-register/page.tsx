import { RegisterScreen } from "@/features/staff/RegisterScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("staffRegister.title"));

/** ADR-0067 (FR-STF-003, FR-STF-039): the staff register, people with and without a login. */
export default function StaffRegisterPage() {
  return <RegisterScreen />;
}
