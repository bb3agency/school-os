import { SettingsScreen } from "@/features/staff/SettingsScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("staffRegister.settings.title"));

/** ADR-0067 (FR-STF-001, FR-STF-039): the school's switch for the staff register. */
export default function StaffRegisterSettingsPage() {
  return <SettingsScreen />;
}
