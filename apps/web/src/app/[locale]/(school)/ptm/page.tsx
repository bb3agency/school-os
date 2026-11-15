import { PtmScreen } from "@/features/ptm/PtmScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("ptm.title"));

/** Wave F7 (FR-PTM-005, FR-PTM-030): this year's parent-teacher meetings. */
export default function PtmPage() {
  return <PtmScreen />;
}
