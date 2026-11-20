import { notFound } from "next/navigation";
import { RestoreDrillDetailScreen } from "@/features/platform/drills/RestoreDrillDetailScreen";
import { pageMetadata } from "@/lib/metadata";
import { UUID_PATTERN } from "@/lib/validation";

export const generateMetadata = pageMetadata((t) => t("platform.drills.detailTitle"));

type Props = { params: Promise<{ locale: string; drillId: string }> };

/** Wave F13, FR-PLT-113..114: one restore drill with its RPO, RTO and checks (read-only). */
export default async function PlatformRestoreDrillPage({ params }: Props) {
  const { drillId } = await params;
  if (!UUID_PATTERN.test(drillId)) notFound();
  return <RestoreDrillDetailScreen drillId={drillId} />;
}
