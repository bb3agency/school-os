import { DrillsScreen } from "@/features/platform/drills/DrillsScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("platform.drills.title"));

/** F11-E, FR-PLT-097..105: the CERT-In point of contact and restore drills. */
export default function PlatformDrillsPage() {
  return <DrillsScreen />;
}
