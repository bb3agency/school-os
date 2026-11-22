import { notFound } from "next/navigation";
import { DeploymentDetailScreen } from "@/features/platform/fleet/DeploymentDetailScreen";
import { pageMetadata } from "@/lib/metadata";
import { UUID_PATTERN } from "@/lib/validation";

export const generateMetadata = pageMetadata((t) => t("platform.fleet.detailTitle"));

type Props = { params: Promise<{ locale: string; deploymentId: string }> };

/**
 * Wave F14, FR-PLT-115..117: one deployment with its health, versions, heartbeat key ids and
 * WhatsApp relay (GET /platform/deployments/{id}, GET …/{id}/whatsapp-relay).
 */
export default async function PlatformDeploymentPage({ params }: Props) {
  const { deploymentId } = await params;
  if (!UUID_PATTERN.test(deploymentId)) notFound();
  return <DeploymentDetailScreen deploymentId={deploymentId} />;
}
