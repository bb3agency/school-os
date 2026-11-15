import { notFound } from "next/navigation";
import { GroupDetailScreen } from "@/features/platform/groups/GroupDetailScreen";
import { pageMetadata } from "@/lib/metadata";
import { UUID_PATTERN } from "@/lib/validation";

export const generateMetadata = pageMetadata((t) => t("platform.groups.detailTitle"));

type Props = { params: Promise<{ locale: string; groupId: string }> };

/** FA-09, ADR-0069, FR-PLT-037..046: one group, its schools and its consolidated invoice. */
export default async function PlatformGroupPage({ params }: Props) {
  const { groupId } = await params;
  if (!UUID_PATTERN.test(groupId)) notFound();
  return <GroupDetailScreen groupId={groupId} />;
}
