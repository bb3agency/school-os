import { SponsorsScreen } from "@/features/fees/SponsorsScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("fees.sponsors.title"));

/** FM-11 (FR-FEE-200..220): sponsors, sponsorships and the utilisation report. */
export default function FeeSponsorsPage() {
  return <SponsorsScreen />;
}
