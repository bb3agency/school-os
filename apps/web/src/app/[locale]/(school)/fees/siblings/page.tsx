import { SiblingsScreen } from "@/features/fees/SiblingsScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("fees.siblings.title"));

/** FR-FEE-226..245: sibling concession suggestions, the school's rule and its cost. */
export default function FeeSiblingsPage() {
  return <SiblingsScreen />;
}
