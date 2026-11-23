import { notFound } from "next/navigation";
import { SubscriptionDetailScreen } from "@/features/platform/subscriptions/SubscriptionDetailScreen";
import { pageMetadata } from "@/lib/metadata";
import { UUID_PATTERN } from "@/lib/validation";

export const generateMetadata = pageMetadata((t) => t("platform.subscriptions.detailTitle"));

type Props = { params: Promise<{ locale: string; subscriptionId: string }> };

/** Wave F15, FR-PLT-120..121: one subscription with its billing state and actions. */
export default async function PlatformSubscriptionPage({ params }: Props) {
  const { subscriptionId } = await params;
  if (!UUID_PATTERN.test(subscriptionId)) notFound();
  return <SubscriptionDetailScreen subscriptionId={subscriptionId} />;
}
